"""Test-only cursor observation; no connection, logging or application hooks.

Wrap the driver's cursor for the explicitly selected statement. Other cursor
operations, SQL, parameters and exceptions pass through unchanged. Use a new
wrapper per cursor/request; captured rows must stay in authorized local tools.
"""


class RecordingError(RuntimeError):
    pass


class FetchRecorder:
    def __init__(self):
        self._batches = []
        self.started = False
        self.completed = False
        self.failure = None

    @property
    def batches(self):
        return tuple(self._batches)

    def start(self):
        if self.started:
            raise RecordingError('A recording cannot be reused for another execution.')
        self.started = True

    def fail(self, stage, exc):
        # Preserve only structural diagnostics, never exception text or args.
        self.failure = (stage, type(exc).__name__)

    def add_batch(self, rows):
        if not self.started or self.completed or self.failure is not None:
            raise RecordingError('Recording is not accepting fetch batches.')
        batch = tuple(tuple(row) for row in rows)
        self._batches.append(batch)
        if not batch:
            self.completed = True

    def result(self):
        if self.failure is not None:
            raise RecordingError('Execution or fetching failed.') from None
        if not self.started or not self.completed:
            raise RecordingError('Fetching has not completed.')
        return tuple(row for batch in self._batches for row in batch)


class RecordingCursor:
    def __init__(self, cursor, expected_sql):
        self._cursor = cursor
        self._expected_sql = expected_sql
        self._active = False
        self.recorder = FetchRecorder()

    def __getattr__(self, name):
        return getattr(self._cursor, name)

    def execute(self, sql, *args, **kwargs):
        self._active = sql == self._expected_sql
        if self._active:
            self.recorder.start()
        try:
            return self._cursor.execute(sql, *args, **kwargs)
        except Exception as exc:
            if self._active:
                self.recorder.fail('query_execute', exc)
            raise

    def fetchmany(self, *args, **kwargs):
        try:
            rows = self._cursor.fetchmany(*args, **kwargs)
        except Exception as exc:
            if self._active:
                self.recorder.fail('result_fetch', exc)
            raise
        if self._active:
            self.recorder.add_batch(rows)
        return rows


def assert_count_matches(recorder, response_rows):
    """Compare independent fetched evidence to response rows; never rebuild it."""
    rows = recorder.result()
    if (len(rows) != 1 or len(rows[0]) != 1
            or type(rows[0][0]) is not int or rows[0][0] < 0):
        raise AssertionError('Fetched evidence is not one valid count row.')
    if (not isinstance(response_rows, list) or len(response_rows) != 1
            or not isinstance(response_rows[0], dict)
            or type(response_rows[0].get('total_count')) is not int
            or response_rows != [{'total_count': rows[0][0]}]):
        raise AssertionError('Response count differs from fetched evidence.')
    return rows[0][0]
