"""Owner dashboard: reviewed metadata, bounded Reader queries, no model."""
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from threading import Event, Lock, Thread
from time import monotonic, perf_counter
from uuid import uuid4

from app.core.text_normalization import normalize_text
from app.services.timefilter import _gregorian_to_jalali
from app.sql_agent.sql_budget import native_timeout_limit
from app.sql_agent.temporal_contract import calculate_temporal_bounds, format_temporal_display
from app.sql_agent.trace import event, public_trace_id
from app.text2sql.active_answers import active_titles
from app.text2sql.catalog import ident
from app.text2sql.engine import compile_engine
from app.text2sql.reader import ReadError
from app.text2sql.report_filters import default_report_filters
from app.text2sql.service import StopTurn
from app.text2sql.time_defaults import creation_time_projection
from app.text2sql.understood_sql import CREATED_FIELD, Filter, filter_sql
from app.text2sql.validation import InvalidQuery


REFRESH_SECONDS = 600
MANUAL_SECONDS = 30
SQL_SECONDS = 10
UNAVAILABLE = "فعلاً در دسترس نیست"


def quote(identifier):
    return f"[{ident(identifier)}]"


def reviewed_field(spec, field):
    if field not in spec["columns"]:
        raise InvalidQuery("dashboard_column")
    return quote(field)


def utc_parameter(value):
    return value.isoformat(timespec="milliseconds")


def buckets(now, days):
    starts = [calculate_temporal_bounds("today", now=now-timedelta(days=offset))
              for offset in reversed(range(days))]
    for index, bounds in enumerate(starts):
        day = bounds.start_tehran.date()
        label = "/".join(f"{part:02d}" for part in _gregorian_to_jalali(day.year, day.month, day.day))
        yield (label, bounds.start_utc, starts[index + 1].start_utc if index + 1 < days else bounds.end_utc)


class DashboardQueries:
    def __init__(self, installation, source):
        self.installation, self.source = installation, source
        self.spec = spec = installation.sources[source]
        self.key = reviewed_field(spec, spec["key"])
        self.time = reviewed_field(spec, CREATED_FIELD)
        self.table = f"{quote(spec['schema'])}.{quote(spec['table'])}"
        self.defaults = default_report_filters(spec)

    def _range(self, start, end):
        return f"{self.time} >= @range_start AND {self.time} < @range_end", {
            "range_start": utc_parameter(start), "range_end": utc_parameter(end),
        }

    def _select(self, select, where, params, *, suffix=""):
        if self.defaults:
            where = f"{where} AND {filter_sql(self.defaults)}"
            params.update(pair for item in self.defaults for pair in item.parameters().items())
        return compile_engine(f"SELECT {select} FROM {self.table} WHERE {where}{suffix}", params,
                              self.installation, (self.source,), None, "query")

    def counts(self, ranges):
        where, params = self._range(min(item[1] for item in ranges), max(item[2] for item in ranges))
        columns = []
        for index, (_, start, end) in enumerate(ranges):
            low, high = f"from_{index}", f"until_{index}"
            params.update({low: utc_parameter(start), high: utc_parameter(end)})
            columns.append(f"COUNT_BIG(CASE WHEN {self.time} >= @{low} AND {self.time} < @{high} "
                           f"THEN {self.key} ELSE NULL END) AS [Count{index}]")
        return self._select(", ".join(columns), where, params)

    def grouped(self, field, bounds, *, limit, include_missing=False):
        column = reviewed_field(self.spec, field)
        where, params = self._range(*bounds)
        if not include_missing:
            where += f" AND {column} IS NOT NULL"
        return self._select(f"TOP ({limit}) {column}, COUNT_BIG({self.key}) AS [TotalCount]",
                            where, params,
                            suffix=f" GROUP BY {column} ORDER BY COUNT_BIG({self.key}) DESC, {column}")

    def last_record_time(self, end):
        return self._select(f"MAX({self.time}) AS [LastRecordTime]", f"{self.time} < @range_end",
                            {"range_end": utc_parameter(end)})

    def people_total(self, field, bounds):
        column = reviewed_field(self.spec, field)
        where, params = self._range(*bounds)
        return self._select(f"COUNT_BIG(DISTINCT {column}) AS [PeopleCount]", where, params)

    def recent(self, fields, bounds, limit):
        columns = [reviewed_field(self.spec, field) for field in fields]
        where, params = self._range(*bounds)
        return self._select(f"TOP ({limit}) " + ", ".join(columns), where, params,
                            suffix=f" ORDER BY {self.time} DESC, {self.key} DESC")


class DashboardTimeout(RuntimeError):
    pass


def person_field(spec):
    excluded = set(spec.get("non_attributable_columns", ()))
    for field in spec.get("person_columns", ()):
        column = spec["columns"].get(field)
        if (column is not None and field not in excluded and column.get("attributable", True)
                and not column.get("integration_account", False)):
            return field
    return None


def detail_person_field(spec):
    """Choose an explicitly attributable person role from reviewed source metadata."""
    if spec.get("person_columns"):
        return person_field(spec)
    roles = {"person", "assignee", "creator", "owner"}
    role_titles = {"کارشناس", "نام کارشناس", "مسئول", "نام مسئول", "ثبت کننده", "نام ثبت کننده", "نام مالک"}
    labels = spec.get("panel_labels", {})
    declared = tuple(name for name, column in spec["columns"].items()
                     if column.get("role") in roles or normalize_text(labels.get(name)) in role_titles)
    # Without an explicit ordering, never choose among multiple possible person roles.
    return person_field({**spec, "person_columns": declared}) if len(declared) == 1 else None


def named_counts(rows, spec):
    return [[str(name) + (" (کاربر سیستمی)" if name in spec.get("system_users", ()) else ""), count]
            for name, count in rows]


def detail_day(run, queries, current, today):
    if current:
        return today, False
    rows = run("last_record_time", queries.last_record_time(today.start_utc))
    if not rows or rows[0][0] is None:
        return None, False
    instant = rows[0][0]
    if isinstance(instant, str):
        instant = datetime.fromisoformat(instant)
    past = calculate_temporal_bounds("today", now=instant)
    return calculate_temporal_bounds("yesterday", now=past.start_tehran + timedelta(days=1)), True


def people_detail(run, queries, field, bounds, metric="detail_people"):
    limit = 10
    pairs = run(metric, queries.grouped(field, bounds, limit=limit + 1), limit + 1)
    total = (integer_counts(run(metric + "_total", queries.people_total(field, bounds)), 1)[0]
             if len(pairs) > limit else len(pairs))
    return {"people": named_counts(pairs[:limit], queries.spec), "people_total": total}


def breakdown_field(spec):
    fields = spec.get("codes", {})
    # Reviewed category configuration wins. Projection order is the stable default.
    return spec.get("dashboard_breakdown_column") or next(
        (name for name in spec["columns"] if fields.get(name)), None)


def option_label(labels, value):
    code = int(value) if type(value) is bool else value
    return labels.get(str(code), "نامشخص")


def recent_title_field(spec):
    titles = {"title", "name", "full name", "fullname", "subject", "عنوان", "موضوع", "نام"}
    labels = spec.get("panel_labels", {})
    for field, column in spec["columns"].items():
        role = column.get("role")
        label = labels.get(field) or column.get("meaning")
        if role in {"title", "primary_name"} or normalize_text(label) in titles:
            if column.get("type") in {"nvarchar", "varchar", "nchar", "char"}:
                return field
    return None


def recent_detail(run, queries, person, day):
    spec = queries.spec
    detail = {"day": day.start_tehran.isoformat() if day else None, "columns": [], "rows": []}
    if not day:
        return detail
    category = breakdown_field(spec)
    title = recent_title_field(spec)

    fields = {CREATED_FIELD: "ساعت تهران"}
    if person:
        fields[person] = "شخص"
    if category:
        fields[category] = spec.get("panel_labels", {}).get(category) or "نوع یا وضعیت"
    if title and title not in fields:
        fields[title] = "عنوان"

    rows = []
    for row in run("recent", queries.recent(fields, day, 10), 10):
        item = dict(zip(fields, row))
        item[CREATED_FIELD] = format_temporal_display(item[CREATED_FIELD]).partition(" ")[2]
        if person and item[person] in spec.get("system_users", ()):
            item[person] += " (کاربر سیستمی)"
        if category:
            item[category] = option_label(spec["codes"][category], item[category])
        rows.append(item)
    if category and all(item[category] == "نامشخص" for item in rows):
        fields.pop(category)
    detail.update(columns=list(fields.values()), rows=[[row[field] for field in fields] for row in rows])
    return detail


def dashboard_source(spec):
    column = spec["columns"].get(CREATED_FIELD, {})
    return (spec.get("dashboard_visible", True) and column.get("timezone") == "UTC"
            and column.get("type", "").casefold().startswith(("date", "smalldatetime")))


def integer_counts(rows, size):
    if (len(rows) != 1 or len(rows[0]) != size
            or any(type(value) is not int or value < 0 for value in rows[0])):
        raise InvalidQuery("dashboard_count_shape")
    return rows[0]


class Dashboard:
    def __init__(self, engine, principal, authorize, *, utcnow=None, tick=monotonic):
        self.engine, self.principal, self.authorize = engine, principal, authorize
        self.utcnow = utcnow or (lambda: datetime.now(timezone.utc))
        self.tick = tick
        self.lock = Lock()
        self.wake, self.halt = Event(), Event()
        self.cached = None
        self.updated_tick = -REFRESH_SECONDS
        self.last_manual = -MANUAL_SECONDS
        self.running = False
        self.thread = None

    @property
    def manager(self):
        return getattr(self.engine, "schema_manager", None)

    def version(self):
        return self.manager.version() if self.manager is not None else 0

    def _snapshot(self):
        manager = self.manager
        with manager.lock if manager is not None else nullcontext():
            version = self.version()
            installation = self.engine.installation
            if manager is not None:
                installation = manager.installation_for(installation, uuid4().hex)
        if getattr(getattr(self.engine, "features", None), "default_time_createdon", False):
            installation = creation_time_projection(installation)
        return version, installation

    def build(self):
        if not self.authorize(self.principal):
            raise PermissionError("dashboard_access")
        version, installation = self._snapshot()
        now = self.utcnow()
        today, month = (calculate_temporal_bounds(period, now=now) for period in ("today", "this_month"))
        token = self.engine._turn_installation.set(installation)
        try:
            cards = [self._card(installation, source, title, now, today, month)
                     for source, title in active_titles(installation).items()
                     if dashboard_source(installation.sources[source])]
        finally:
            self.engine._turn_installation.reset(token)
        return {"version": version, "cards": cards, "updated_at": self.utcnow().isoformat(),
                "as_of": now.isoformat()}

    def _card(self, installation, source, title, now, today, month):
        rid = uuid4().hex
        durations = {}

        def run(metric, query, limit=1):
            if self.halt.is_set():
                raise StopTurn("cancelled")
            self.engine._permit(self.principal, (source,))
            started = perf_counter()
            try:
                with native_timeout_limit(SQL_SECONDS):
                    return self.engine.reader.execute(query, rid, stage="dashboard", timeout=SQL_SECONDS,
                                                      limit=limit).rows
            except ReadError:
                if perf_counter() - started >= SQL_SECONDS - 0.1:
                    raise DashboardTimeout() from None
                raise
            finally:
                elapsed = round((perf_counter() - started) * 1000, 1)
                durations[metric] = durations.get(metric, 0) + elapsed
                event(rid, "dashboard_query", stage="dashboard", source=source, metric=metric, elapsed_ms=elapsed)

        def series(days):
            ranges = list(buckets(now, days))
            values = []
            for index in range(0, days, 10):
                batch = ranges[index:index+10]
                values.extend(integer_counts(run("daily", queries.counts(batch)), len(batch)))
            return list(zip((item[0] for item in ranges), values))

        card = {"title": title, "trace": public_trace_id(rid)}
        try:
            queries = DashboardQueries(installation, source)
            current, monthly = integer_counts(run("totals", queries.counts(
                [("today", *today), ("month", *month)])), 2)
            notes = []
            try:
                daily = series(30)
            except DashboardTimeout:
                daily = series(14)
                notes.append("روند بر اساس ۱۴ روز اخیر است.")
            people = None
            spec = queries.spec
            if field := person_field(spec):
                try:
                    ranking = run("people", queries.grouped(field, month, limit=5), 5)
                except DashboardTimeout:
                    recent = calculate_temporal_bounds("recent_days", now=now, n_days=14)
                    ranking = run("people", queries.grouped(field, recent, limit=5), 5)
                    notes.append("رتبه‌بندی افراد بر اساس ۱۴ روز اخیر است.")
                people = named_counts(ranking, spec)
            breakdown = None
            if field := breakdown_field(spec):
                labels = spec["codes"][field]
                counts = run("breakdown", queries.grouped(field, month, limit=8, include_missing=True), 8)
                if sum(count for _, count in counts) < monthly:
                    counts = counts[:7]
                breakdown = [[option_label(labels, value), count] for value, count in counts]
                if other := monthly - sum(count for _, count in counts):
                    breakdown.append(["سایر", other])
            card.update(today=current, month=monthly, daily=daily, people=people, breakdown=breakdown,
                        filters=[item.label for item in queries.defaults], notes=notes)
        except Exception as error:
            card["error"] = UNAVAILABLE
            event(rid, "dashboard_card_error", stage="dashboard", source=source,
                  code=getattr(error, "code", type(error).__name__))
        if not card.get("error") and getattr(getattr(self.engine, "features", None), "dashboard_detail", False):
            def mark_error(part, error):
                card[part] = {"error": UNAVAILABLE}
                event(rid, "dashboard_card_error", stage="dashboard", source=source,
                      code=getattr(error, "code", type(error).__name__))

            field = detail_person_field(queries.spec)
            try:
                day, previous = detail_day(run, queries, current, today)
            except Exception as error:
                mark_error("recent", error)
                if field:
                    card["detail"] = {"error": UNAVAILABLE}
            else:
                if field:
                    try:
                        detail = {"day": day.start_tehran.isoformat() if day else None, "previous": previous,
                                  "people": [], "people_total": 0}
                        if day:
                            detail.update(people_detail(run, queries, field, day))
                        card["detail"] = detail
                    except Exception as error:
                        mark_error("detail", error)
                try:
                    card["recent"] = recent_detail(run, queries, field, day)
                except Exception as error:
                    mark_error("recent", error)
            if field:
                card["period_people"] = {
                    "today": card.get("detail", {"error": UNAVAILABLE}) if current
                    else {"people": [], "people_total": 0},
                }
                try:
                    card["period_people"]["month"] = people_detail(run, queries, field, month, "month_detail_people")
                except Exception as error:
                    card["period_people"]["month"] = {"error": UNAVAILABLE}
                    event(rid, "dashboard_card_error", stage="dashboard", source=source,
                          code=getattr(error, "code", type(error).__name__))
        return {**card, "query_ms": durations}

    def status(self, refresh=False):
        version = self.version()
        with self.lock:
            now = self.tick()
            if refresh and now - self.last_manual < MANUAL_SECONDS:
                return {"retry_after": max(1, round(MANUAL_SECONDS - (now - self.last_manual)))}
            if refresh:
                self.last_manual = now
            current = self.cached if self.cached and self.cached["version"] == version else None
            if not self.running and (refresh or current is None or now - self.updated_tick >= REFRESH_SECONDS):
                self.wake.set()
            return {**(current or {"version": version, "cards": [], "updated_at": None}),
                    "refreshing": self.running or self.wake.is_set(),
                    "retry_after": max(0, round(MANUAL_SECONDS - (now - self.last_manual)))}

    def start(self):
        if self.thread is None:
            self.thread = Thread(target=self._refresh, name="owner-dashboard", daemon=True)
            self.thread.start()

    def _refresh(self):
        while not self.halt.is_set():
            self.wake.wait(REFRESH_SECONDS)
            with self.lock:
                self.wake.clear()
                self.running = True
            if self.halt.is_set():
                break
            try:
                result = self.build()
                with self.lock:
                    self.cached = result
                    self.updated_tick = self.tick()
            except (PermissionError, OSError, ValueError, RuntimeError) as error:
                event(None, "dashboard_refresh_error", stage="dashboard", code=type(error).__name__)
            finally:
                with self.lock:
                    self.running = False

    def close(self):
        self.halt.set()
        self.wake.set()
