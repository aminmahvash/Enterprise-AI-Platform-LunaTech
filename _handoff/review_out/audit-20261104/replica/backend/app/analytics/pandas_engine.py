"""Pandas-based analytics engine.

The LLM is only used to translate a natural-language question into a
constrained, declarative operation spec. The actual computation is always
performed by pandas over the real data, so the result is exact rather than
the model "guessing" the answer.
"""

import json
import re
import logging

import pandas as pd

from app.analytics.base import AnalyticsEngine, AnalyticsResult
from app.providers.base import ModelProvider

logger = logging.getLogger(__name__)

_ALLOWED_OPS = {"max", "min", "sum", "mean", "count", "sort", "group", "filter"}
_DESCRIPTIVE_PATTERNS = (
    "راجع به چیست",
    "درباره چیست",
    "چه اطلاعاتی دارد",
    "چه داده",
    "چه ستون",
    "ستون ها",
    "ستون‌ها",
    "ساختار داده",
    "محتوای فایل",
    "توضیح فایل",
    "معرفی فایل",
)
_HYBRID_PATTERNS = ("توضیح", "شرح", "چرا", "تحلیل کن", "بررسی کن")


def _normalize_text(text: str) -> str:
    return " ".join(text.lower().replace("ي", "ی").replace("ك", "ک").split())


def _infer_target_column(df: pd.DataFrame) -> str | None:
    candidates = [
        col for col in df.columns
        if str(col).lower() in {"label", "target", "class", "potability", "result", "category", "y"}
    ]
    return candidates[0] if candidates else None


def _dataset_summary(df: pd.DataFrame, filename: str) -> dict:
    summary: dict[str, object] = {
        "filename": filename,
        "row_count": int(len(df)),
        "column_count": int(len(df.columns)),
        "column_names": [str(c) for c in df.columns],
        "data_types": {str(col): str(dtype) for col, dtype in df.dtypes.items()},
        "null_counts": {str(col): int(df[col].isna().sum()) for col in df.columns},
        "samples": _table(df.head(5))["rows"],
    }
    label_col = _infer_target_column(df)
    if label_col:
        summary["label_column"] = label_col
        summary["label_values"] = df[label_col].dropna().astype(str).value_counts().head(5).to_dict()
    numeric = df.select_dtypes(include="number")
    numeric_summary: dict[str, dict[str, float]] = {}
    for col in numeric.columns[:8]:
        numeric_summary[str(col)] = {
            "min": float(numeric[col].min()) if pd.notna(numeric[col].min()) else None,
            "max": float(numeric[col].max()) if pd.notna(numeric[col].max()) else None,
            "mean": float(numeric[col].mean()) if pd.notna(numeric[col].mean()) else None,
        }
    if numeric_summary:
        summary["numeric_summary"] = numeric_summary
    categorical_cols = [c for c in df.columns if c not in numeric.columns]
    categorical_info: dict[str, list] = {}
    for col in categorical_cols[:8]:
        values = df[col].dropna().astype(str).value_counts().head(5)
        categorical_info[str(col)] = [{"value": str(idx), "count": int(val)} for idx, val in values.items()]
    if categorical_info:
        summary["categorical_summary"] = categorical_info
    return summary


class PandasAnalyticsEngine(AnalyticsEngine):
    def __init__(self, model_provider: ModelProvider) -> None:
        self._model = model_provider

    def analyze(
        self,
        question: str,
        columns: list[str],
        rows: list[dict],
        filename: str,
    ) -> AnalyticsResult:
        df = pd.DataFrame(rows, columns=columns)
        if df.empty:
            return AnalyticsResult(answer="فایل جدولی فاقد داده است.", table=_table(df))

        if self._is_descriptive_question(question):
            return self._describe_file(df, question, filename)

        spec = self._interpret(question, columns, filename)
        op = spec.get("op", "").lower()
        if op not in _ALLOWED_OPS:
            return AnalyticsResult(answer="متوجه نوع تحلیل موردنظر نشدم. لطفاً سؤال را دقیق‌تر بپرسید.", table=_table(df))

        try:
            result_df = self._execute(df, spec)
        except Exception as exc:
            return AnalyticsResult(answer=f"خطا در تحلیل داده: {exc}", table=_table(df))

        summary = self._summarize(df, result_df, spec)
        if self._is_hybrid_question(question):
            summary = self._explain_analysis(question, filename, spec, result_df, summary)
        return AnalyticsResult(answer=summary, table=_table(result_df), operation=op)

    def _is_descriptive_question(self, question: str) -> bool:
        normalized = _normalize_text(question)
        return any(pattern in normalized for pattern in _DESCRIPTIVE_PATTERNS)

    def _is_hybrid_question(self, question: str) -> bool:
        normalized = _normalize_text(question)
        return any(pattern in normalized for pattern in _HYBRID_PATTERNS)

    def _explain_analysis(self, question: str, filename: str, spec: dict, result_df: pd.DataFrame, exact_summary: str) -> str:
        """Use LLM only to word the already-calculated pandas result naturally."""
        response = self._model.generate(
            f"فایل: {filename}\nسؤال: {question}\nعملیات دقیق: {spec}\n"
            f"نتیجه محاسبه واقعی: {exact_summary}\nداده نتیجه: {_table(result_df)}",
            system="به فارسی، نتیجه محاسبه واقعی را طبیعی توضیح بده. هیچ عدد جدیدی نساز و نتیجه را تغییر نده.",
        )
        return response.content if hasattr(response, "content") else str(response)

    def _describe_file(self, df: pd.DataFrame, question: str, filename: str) -> AnalyticsResult:
        """Describe actual tabular metadata instead of running a numeric operation."""
        samples = _table(df.head(5))
        summary = _dataset_summary(df, filename)
        system = "خلاصه دقیق بده."
        prompt = json.dumps({"question": question, "summary": summary}, ensure_ascii=False, default=str)
        try:
            response = self._model.generate(prompt, system=system)
            answer = response.content if hasattr(response, "content") else str(response)
        except Exception as exc:
            provider = getattr(self._model, "name", "unknown")
            logger.exception("Descriptive analytics provider call failed (provider=%s)", provider)
            raise ValueError(
                f"خطا در صدا زدن به سرویس هوش مصنوعی (provider: {provider}). "
                f"تنظیمات DEFAULT_PROVIDER و کلید/آدرس API مربوطه را بررسی کنید. جزئیات: {exc}"
            ) from exc
        return AnalyticsResult(answer=answer, table=samples, operation="describe")

    def _interpret(self, question: str, columns: list[str], filename: str) -> dict:
        system = (
            "تو یک مترجم سؤال طبیعی به عملیات تحلیلی هستی. فقط JSON خروجی بده و هیچ چیز دیگر. "
            f"ستون‌های موجود: {columns}. "
            "خروجی را با یکی از این عملیات تولید کن: max, min, sum, mean, count, sort, group, filter."
            "قالب: {\"op\":\"...\",\"column\":\"...\",\"group_by\":\"...\",\"value\":\"...\",\"ascending\":true}"
            "مقدار value برای filter مقدار جستجو و برای sort نام ستون مرتب‌سازی است."
        )
        prompt = f"فایل: {filename}\nسؤال: {question}"
        try:
            resp = self._model.generate(prompt, system=system)
        except Exception as exc:
            provider = getattr(self._model, "name", "unknown")
            logger.exception("Analytics provider call failed (provider=%s)", provider)
            raise ValueError(
                f"خطا در صدا زدن به سرویس هوش مصنوعی (provider: {provider}). "
                f"تنظیمات DEFAULT_PROVIDER و کلید/آدرس API مربوطه را بررسی کنید. جزئیات: {exc}"
            ) from exc
        raw = resp.content if hasattr(resp, "content") else str(resp)
        return self._parse_json(raw)

    def _parse_json(self, raw: str) -> dict:
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if not match:
            return {}
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            return {}

    def _execute(self, df: pd.DataFrame, spec: dict) -> pd.DataFrame:
        op = spec["op"].lower()
        column = spec.get("column")
        numeric_cols = df.select_dtypes(include="number").columns.tolist()
        col = column if column in df.columns else (numeric_cols[0] if numeric_cols else df.columns[0])

        if op == "max":
            return df[df[col] == df[col].max()]
        if op == "min":
            return df[df[col] == df[col].min()]
        if op == "sum":
            return df.agg({col: "sum"}).to_frame().T if pd.api.types.is_numeric_dtype(df[col]) else df.head()
        if op == "mean":
            return df.agg({col: "mean"}).to_frame().T if pd.api.types.is_numeric_dtype(df[col]) else df.head()
        if op == "count":
            return df.agg({col: "count"}).to_frame().T
        if op == "sort":
            ascending = bool(spec.get("ascending", False))
            return df.sort_values(by=col, ascending=ascending)
        if op == "group":
            group_by = spec.get("group_by") or df.columns[0]
            agg_col = col
            return (
                df.groupby(group_by, as_index=False)[agg_col]
                .sum()
                .sort_values(by=agg_col, ascending=False)
            )
        if op == "filter":
            value = spec.get("value")
            mask = df[col].astype(str).str.contains(str(value), case=False, na=False)
            return df[mask]
        return df

    def _summarize(self, df: pd.DataFrame, result_df: pd.DataFrame, spec: dict) -> str:
        op = spec.get("op", "").lower()
        col = spec.get("column") or df.columns[0]
        n = len(result_df)
        if op == "max":
            return f"بیشترین مقدار در ستون «{col}»: مقدار {result_df[col].iloc[0]} — {n} ردیف با این مقدار."
        if op == "min":
            return f"کمترین مقدار در ستون «{col}»: مقدار {result_df[col].iloc[0]} — {n} ردیف با این مقدار."
        if op == "sum":
            return f"مجموع ستون «{col}» برابر است با: {result_df[col].iloc[0]}"
        if op == "mean":
            return f"میانگین ستون «{col}» برابر است با: {result_df[col].iloc[0]}"
        if op == "count":
            return f"تعداد ردیف‌های دارای مقدار در ستون «{col}»: {result_df[col].iloc[0]}"
        if op in ("sort", "group", "filter"):
            return f"نتیجه تحلیل (بر اساس «{op}») — {n} ردیف:"
        return "نتیجه تحلیل:"


def _table(df: pd.DataFrame) -> dict:
    df = df.head(100).fillna("")
    return {
        "columns": [str(c) for c in df.columns],
        "rows": [dict(zip(map(str, df.columns), r)) for r in df.itertuples(index=False, name=None)],
    }
