"""耕地质量等级评价单元属性一致性检查。

读取 FileGDB（需 pyogrio）或 CSV/XLSX，生成供 Excel 报告使用的 JSON 数据。
标准字段、隶属度及字段核验小数位均集中于 quality_check_config.json，可按复核后的规范调整。
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any
from decimal import Decimal, ROUND_HALF_UP

import numpy as np
import pandas as pd


ADMIN_FIELDS = ["PXZQMC", "CXZQMC", "XZQMC", "TXZQMC", "XZCMC"]
ADMIN_LABELS = ["省", "市", "县", "乡镇", "村"]


def load_frame(path: Path, layer: str | None) -> pd.DataFrame:
    suffix = path.suffix.lower()
    if suffix == ".gdb":
        try:
            import pyogrio
        except ImportError as error:
            raise SystemExit("读取 FileGDB 需要 pyogrio：python -m pip install pyogrio") from error
        if not layer:
            raise SystemExit("输入为 .gdb 时必须指定 --layer 图层名称。")
        # pyogrio.read_dataframe requires GeoPandas even when geometry is not
        # needed.  The raw reader avoids that unnecessary dependency.
        metadata, _, _, arrays = pyogrio.raw.read(path, layer=layer, read_geometry=False)
        return pd.DataFrame(dict(zip(metadata["fields"].tolist(), arrays)))
    if suffix == ".csv":
        return pd.read_csv(path, dtype=object)
    if suffix in {".xlsx", ".xls"}:
        return pd.read_excel(path, dtype=object)
    raise SystemExit("仅支持 .gdb、.csv、.xlsx、.xls。")


def clean_value(value: Any) -> Any:
    if pd.isna(value):
        return None
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float) and math.isfinite(value):
        return round(value, 8)
    return value


def is_blank(value: Any) -> bool:
    return pd.isna(value) or (isinstance(value, str) and not value.strip())


def is_zero(value: Any) -> bool:
    if is_blank(value) or isinstance(value, str):
        return False
    try:
        return float(value) == 0
    except (TypeError, ValueError):
        return False


def display_number(value: float | None, digits: int = 4) -> float | None:
    return None if value is None or pd.isna(value) else round(float(value), digits)


def value_decimal_places(value: Any, max_digits: int = 15, float32_storage: bool = False) -> int | None:
    """返回数值有效小数位数，并忽略FileGDB单精度浮点存储尾差。"""
    if is_blank(value):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    # FileGDB 的 Float 字段读入为 float32，例如 0.65 可能成为
    # 0.6499999762。其相对有效精度约为 1e-7，不能把二进制尾差当成
    # 用户保留的小数位。Double/CSV/Excel 仍采用严格的 1e-12。
    relative_tolerance = 1e-7 if float32_storage else 1e-12
    tolerance = max(relative_tolerance, abs(number) * relative_tolerance)
    for digits in range(max_digits + 1):
        if abs(number - round(number, digits)) <= tolerance:
            return digits
    return max_digits


def infer_field_decimal_places(series: pd.Series) -> int:
    """按整列最大有效小数位推断该字段执行 ROUND 时采用的位数。"""
    dtype = getattr(series, "dtype", None)
    float32_storage = bool(
        pd.api.types.is_float_dtype(dtype) and getattr(dtype, "itemsize", 8) <= 4
    )
    places = (value_decimal_places(value, float32_storage=float32_storage) for value in series)
    return max((digits for digits in places if digits is not None), default=0)


def configured_decimal_places(
    frame: pd.DataFrame, field: str, config: dict[str, Any], config_key: str
) -> int:
    """优先使用配置的字段位数；未配置时按整列自动推断。"""
    configured = config.get(config_key, {}).get(field)
    if configured is None or configured == "auto":
        return infer_field_decimal_places(frame[field])
    digits = int(configured)
    if not 0 <= digits <= 15:
        raise SystemExit(f"字段 {field} 的核验小数位必须在 0—15 之间。")
    return digits


def membership(value: Any, spec: dict[str, Any]) -> float | None:
    if is_blank(value):
        return None
    if spec["type"] == "concept":
        return spec["mapping"].get(str(value).replace("\n", "").strip())

    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    a, c = float(spec["a"]), spec.get("c")
    formula = spec["formula"]
    u_min, u_max = float(spec["u_min"]), float(spec["u_max"])
    if formula == "upper":
        if x <= u_min:
            return 0.0
        if x >= u_max:
            return 1.0
        return 1 / (1 + a * (x - float(c)) ** 2)
    if formula == "lower":
        if x <= u_min:
            return 1.0
        if x >= u_max:
            return 0.0
        return 1 / (1 + a * (x - float(c)) ** 2)
    if formula == "peak":
        if x <= u_min or x >= u_max:
            return 0.0
        return 1 / (1 + a * (x - float(c)) ** 2)
    if formula == "negative_line":
        if x <= u_min:
            return 1.0
        if x >= u_max:
            return 0.0
        return spec["b"] - a * x
    raise ValueError(f"未知隶属函数：{formula}")


def membership_series(values: pd.Series, spec: dict[str, Any]) -> pd.Series:
    """与 membership 等价的整列计算，用于大数据量检查。"""
    if spec["type"] == "concept":
        normalized = values.astype("string").str.replace("\n", "", regex=False).str.strip()
        return pd.to_numeric(normalized.map(spec["mapping"]), errors="coerce")

    x = pd.to_numeric(values, errors="coerce")
    a, c = float(spec["a"]), spec.get("c")
    formula = spec["formula"]
    u_min, u_max = float(spec["u_min"]), float(spec["u_max"])
    if formula == "upper":
        middle = 1 / (1 + a * (x - float(c)) ** 2)
        result = np.where(x <= u_min, 0.0, np.where(x >= u_max, 1.0, middle))
    elif formula == "lower":
        middle = 1 / (1 + a * (x - float(c)) ** 2)
        result = np.where(x <= u_min, 1.0, np.where(x >= u_max, 0.0, middle))
    elif formula == "peak":
        middle = 1 / (1 + a * (x - float(c)) ** 2)
        result = np.where((x <= u_min) | (x >= u_max), 0.0, middle)
    elif formula == "negative_line":
        middle = float(spec["b"]) - a * x
        result = np.where(x <= u_min, 1.0, np.where(x >= u_max, 0.0, middle))
    else:
        raise ValueError(f"未知隶属函数：{formula}")
    output = pd.Series(result, index=values.index, dtype="float64")
    output[x.isna()] = np.nan
    return output


def round_half_up(value: Any, digits: int) -> float | None:
    """按十进制常规四舍五入保留指定位数，避免Python银行家舍入。"""
    if is_blank(value):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    quantum = Decimal(1).scaleb(-digits)
    return float(Decimal(str(number)).quantize(quantum, rounding=ROUND_HALF_UP))


def quality_grade(index_value: Any, thresholds: list[dict[str, Any]], round_digits: int | None = None) -> int | None:
    """按综合指数下限从高到低确定 1—10 等。"""
    if is_blank(index_value):
        return None
    try:
        value = float(index_value)
    except (TypeError, ValueError):
        return None
    if round_digits is not None:
        rounded = round_half_up(value, round_digits)
        if rounded is None:
            return None
        value = rounded
    for item in thresholds:
        lower = item.get("lower")
        if lower is None:
            return int(item["grade"])
        # 阈值按高到低排列，统一采用“包含下限、不包含上限”。
        if value >= float(lower):
            return int(item["grade"])
    return None


def base_row(row: pd.Series) -> dict[str, Any]:
    values = {"内部标识码": clean_value(row.get("NBBSM"))}
    values.update({label: clean_value(row.get(field)) for field, label in zip(ADMIN_FIELDS, ADMIN_LABELS)})
    return values


def append_error(errors: list[dict[str, Any]], row: pd.Series, **details: Any) -> None:
    item = base_row(row)
    item.update(details)
    errors.append(item)


def run_checks(frame: pd.DataFrame, config: dict[str, Any]) -> dict[str, Any]:
    aliases = config["field_aliases"]
    required_fields = config["required_fields"]
    missing_schema = [field for field in required_fields if field not in frame.columns]
    if missing_schema:
        raise SystemExit("数据缺少规范必填字段：" + "、".join(missing_schema))

    expected_region = config.get("region", {})
    for field in ("YJNYQ", "EJNYQ"):
        expected_value = expected_region.get(field)
        if expected_value:
            actual_values = sorted({str(value).strip() for value in frame[field] if not is_blank(value)})
            if actual_values != [expected_value]:
                raise SystemExit(
                    f"数据{aliases[field]}应全部为“{expected_value}”，当前取值为："
                    + "、".join(actual_values or ["空"])
                )

    base_columns = ["NBBSM", *ADMIN_FIELDS]
    base_names = ["内部标识码", *ADMIN_LABELS]
    base_records = {
        row_index: {name: clean_value(values[field]) for field, name in zip(base_columns, base_names)}
        for row_index, values in frame[base_columns].to_dict("index").items()
    }

    def append_at(errors: list[dict[str, Any]], row_index: Any, **details: Any) -> None:
        item = base_records[row_index].copy()
        item.update(details)
        errors.append(item)

    empty_zero: list[dict[str, Any]] = []
    zero_not_allowed = set(config["zero_not_allowed"])
    for field in required_fields:
        values = frame[field]
        blank_mask = values.isna()
        if pd.api.types.is_object_dtype(values.dtype) or pd.api.types.is_string_dtype(values.dtype):
            blank_mask = blank_mask | values.map(lambda value: isinstance(value, str) and not value.strip())
        for row_index in frame.index[blank_mask]:
            append_at(empty_zero, row_index, 错误类型="空值", 字段=field,
                      字段名称=aliases[field], 当前取值=None)
        if field in zero_not_allowed:
            if pd.api.types.is_numeric_dtype(values.dtype):
                zero_mask = ~blank_mask & values.eq(0)
            else:
                zero_mask = ~blank_mask & values.map(is_zero)
            for row_index in frame.index[zero_mask]:
                append_at(empty_zero, row_index, 错误类型="0值", 字段=field,
                          字段名称=aliases[field], 当前取值=clean_value(values.at[row_index]))

    range_errors: list[dict[str, Any]] = []
    for field, limits in config.get("raw_value_ranges", {}).items():
        numeric = pd.to_numeric(frame[field], errors="coerce").astype("float64")
        lower, upper = float(limits["min"]), float(limits["max"])
        range_digits = configured_decimal_places(frame, field, config, "input_decimal_places")
        normalized_numeric = numeric.round(range_digits)
        abnormal = normalized_numeric.notna() & ((normalized_numeric < lower) | (normalized_numeric > upper))
        for row_index in frame.index[abnormal]:
            value = float(normalized_numeric.at[row_index])
            append_at(range_errors, row_index, 字段=field,
                      指标名称=limits.get("label", aliases.get(field, field)), 实际值=value,
                      正常范围=f"[{lower:g}, {upper:g}]",
                      错误说明=f"{limits.get('label', aliases.get(field, field))}{field}={value}，正常范围为[{lower:g}, {upper:g}]")

    membership_errors: list[dict[str, Any]] = []
    calculated_memberships = pd.DataFrame(index=frame.index, dtype="float64")
    membership_digits = int(config.get("membership_comparison_decimal_places", 2))
    if not 0 <= membership_digits <= 15:
        raise SystemExit("隶属度核验小数位必须在 0—15 之间。")
    raw_digits = {
        raw_field: configured_decimal_places(frame, raw_field, config, "input_decimal_places")
        for raw_field, spec in config["memberships"].items()
        if spec["type"] == "number" and raw_field in frame.columns
    }
    for raw_field, spec in config["memberships"].items():
        f_field = spec["membership_field"]
        if raw_field not in frame.columns or f_field not in frame.columns:
            continue
        digits = membership_digits
        raw_values = frame[raw_field]
        if spec["type"] == "number":
            normalized_raw = pd.to_numeric(raw_values, errors="coerce").astype("float64").round(raw_digits[raw_field])
        else:
            normalized_raw = raw_values
        expected = membership_series(normalized_raw, spec)
        actual = pd.to_numeric(frame[f_field], errors="coerce").astype("float64")
        calculated_memberships[f_field] = expected

        raw_blank = raw_values.map(is_blank)
        invalid_mask = expected.isna() & ~raw_blank
        for row_index in frame.index[invalid_mask]:
            append_at(membership_errors, row_index, 字段=aliases[raw_field],
                      取值=clean_value(raw_values.at[row_index]), 期望隶属度=None,
                      实际隶属度=display_number(actual.at[row_index], 10),
                      错误说明="取值不在隶属度配置表中")

        allowed_difference = float(config.get("membership_allowed_difference", 10 ** (-digits)))
        if not math.isfinite(allowed_difference) or allowed_difference < 0:
            raise SystemExit("隶属度允许最大差值必须是非负有限数。")
        comparison_epsilon = min(1e-12, allowed_difference * 1e-8)
        membership_difference = actual.sub(expected).abs()
        central_match = (
            actual.notna()
            & expected.notna()
            & membership_difference.le(allowed_difference + comparison_epsilon)
        )
        error_mask = expected.notna() & ~central_match
        for row_index in frame.index[error_mask]:
            append_at(membership_errors, row_index, 字段=aliases[raw_field],
                      取值=clean_value(raw_values.at[row_index]),
                      参与计算取值=clean_value(normalized_raw.at[row_index]),
                      期望隶属度=display_number(expected.at[row_index], 10),
                      实际隶属度=display_number(actual.at[row_index], 10),
                      核验小数位=digits,
                      允许最大差值=allowed_difference,
                      差值=round(float(actual.at[row_index]) - float(expected.at[row_index]), 10),
                      错误说明=f"实际隶属度与期望隶属度绝对差值超过{allowed_difference:g}")

    forbidden = set(config["clay_forbidden_structures"])
    texture_errors: list[dict[str, Any]] = []
    texture_mask = frame["GCZD"].astype("string").str.strip().isin({"黏土", "重黏土"}) & frame["ZDGX"].astype("string").str.strip().isin(forbidden)
    for row_index in frame.index[texture_mask]:
        append_at(texture_errors, row_index, 耕层质地=clean_value(frame.at[row_index, "GCZD"]),
                  质地构型=clean_value(frame.at[row_index, "ZDGX"]),
                  错误说明="黏土/重黏土不应使用该质地构型")

    diversity: list[dict[str, Any]] = []
    valid = frame.loc[~frame["TZ"].map(is_blank) & ~frame["GCZD"].map(is_blank), ["TZ", "GCZD", "NBBSM"]]
    for soil_type, group in valid.groupby("TZ", dropna=False):
        textures = sorted(str(x).strip() for x in group["GCZD"].unique())
        if len(textures) > 1:
            codes = "、".join(str(clean_value(x)) for x in group["NBBSM"].tolist())
            diversity.append({"土种": clean_value(soil_type), "耕层质地类别数": len(textures),
                              "耕层质地取值": "；".join(textures), "图斑数": len(group),
                              "内部标识码": codes[:30000], "错误说明": "同一土种的耕层质地存在多个类别"})

    weights = config["weights"]
    weight_total = sum(float(weight) for weight in weights.values())
    if abs(weight_total - 1.0) > 0.000001:
        raise SystemExit(f"权重合计必须为 1，当前为 {weight_total:.8f}。")
    composite_errors: list[dict[str, Any]] = []
    composite_digits = int(config.get("composite_comparison_decimal_places", 2))
    if not 0 <= composite_digits <= 15:
        raise SystemExit("综合指数核验小数位必须在 0—15 之间。")
    membership_frame = calculated_memberships.reindex(columns=list(weights))
    expected_indices = membership_frame.mul(pd.Series(weights, dtype="float64")).sum(axis=1, min_count=len(weights))
    invalid_rows = membership_frame.isna().any(axis=1)
    actual_indices = pd.to_numeric(frame["PJZHZS"], errors="coerce").astype("float64")
    for row_index in frame.index[invalid_rows]:
        invalid_fields = membership_frame.columns[membership_frame.loc[row_index].isna()].tolist()
        append_at(composite_errors, row_index, 期望综合指数=None,
                  实际综合指数=display_number(actual_indices.at[row_index], 10), 差值=None,
                  错误说明="无法由原始指标复算以下隶属度：" + "、".join(invalid_fields))

    composite_allowed_difference = float(config.get("composite_allowed_difference", 10 ** (-composite_digits)))
    if not math.isfinite(composite_allowed_difference) or composite_allowed_difference < 0:
        raise SystemExit("综合指数允许最大差值必须是非负有限数。")
    comparison_epsilon = min(1e-12, composite_allowed_difference * 1e-8)
    composite_difference = actual_indices.sub(expected_indices).abs()
    composite_match = (
        actual_indices.notna()
        & expected_indices.notna()
        & composite_difference.le(composite_allowed_difference + comparison_epsilon)
    )
    composite_error_mask = expected_indices.notna() & ~composite_match
    for row_index in frame.index[composite_error_mask]:
        expected_index = float(expected_indices.at[row_index])
        actual_number = actual_indices.at[row_index]
        append_at(composite_errors, row_index, 复算综合指数=round(expected_index, 10),
                  属性表综合指数=display_number(actual_number, 10), 核验小数位=composite_digits,
                  允许最大差值=composite_allowed_difference,
                  差值=None if pd.isna(actual_number) else round(float(actual_number) - expected_index, 10),
                  错误说明=f"属性表综合指数与复算综合指数绝对差值超过{composite_allowed_difference:g}")

    grade_errors: list[dict[str, Any]] = []
    thresholds = config["grade_thresholds"]
    default_grade = int(next(item["grade"] for item in thresholds if item.get("lower") is None))
    grade_round_digits = int(config.get("grade_round_decimal_places", 4))
    rounded_grade_indices = expected_indices.map(lambda value: round_half_up(value, grade_round_digits))
    def grade_series(indices: pd.Series) -> pd.Series:
        conditions = []
        choices = []
        for item in thresholds:
            lower = item.get("lower")
            if lower is None:
                continue
            conditions.append(indices.ge(float(lower)))
            choices.append(int(item["grade"]))
        values = np.select(conditions, choices, default=default_grade).astype("float64")
        result = pd.Series(values, index=frame.index)
        result[indices.isna()] = np.nan
        return result

    calculated_grades = grade_series(rounded_grade_indices)
    actual_grades = pd.to_numeric(frame["ZLDJ"], errors="coerce").astype("float64")
    valid_integer = actual_grades.notna() & actual_grades.mod(1).eq(0) & actual_grades.between(1, 10)
    grade_error_mask = calculated_grades.isna() | ~valid_integer | actual_grades.ne(calculated_grades)
    for row_index in frame.index[grade_error_mask]:
        expected_grade_value = calculated_grades.at[row_index]
        expected_grade = None if pd.isna(expected_grade_value) else int(expected_grade_value)
        explanation = "原始指标无法复算完整隶属度，因而无法复算综合指数" if expected_grade is None else (
            "质量等级必须是1—10的整数" if not valid_integer.at[row_index] else "质量等级与综合指数分档不一致"
        )
        append_at(grade_errors, row_index, 复算综合指数=display_number(expected_indices.at[row_index], 10),
                  等级判定综合指数=display_number(rounded_grade_indices.at[row_index], grade_round_digits),
                  属性表综合指数=display_number(actual_indices.at[row_index], 10), 期望质量等级=expected_grade,
                  实际质量等级=clean_value(frame.at[row_index, "ZLDJ"]), 错误说明=explanation)

    area = pd.to_numeric(frame["GDPCMJ"], errors="coerce")
    usable = area.notna() & calculated_grades.notna()
    weighted_sum = float((area[usable] * calculated_grades[usable]).sum())
    total_area = float(area[usable].sum())
    average = weighted_sum / total_area if total_area else None
    return {
        "汇总": [
            {"项目": "图斑总数", "数值": len(frame)},
            {"项目": "空值/0值错误数", "数值": len(empty_zero)},
            {"项目": "原始指标范围异常项数", "数值": len(range_errors)},
            {"项目": "原始指标范围异常图斑数", "数值": len({item["内部标识码"] for item in range_errors})},
            {"项目": "隶属度不一致数", "数值": len(membership_errors)},
            {"项目": "质地构型组合错误数", "数值": len(texture_errors)},
            {"项目": "土种质地多样性错误土种数", "数值": len(diversity)},
            {"项目": "综合指数累加错误数", "数值": len(composite_errors)},
            {"项目": "质量等级错误数", "数值": len(grade_errors)},
        ],
        "空值和0值": empty_zero,
        "原始指标范围异常": range_errors,
        "隶属度一致性": membership_errors,
        "质地构型组合": texture_errors,
        "土种质地多样性": diversity,
        "综合指数一致性": composite_errors,
        "质量等级正确性": grade_errors,
        "县域平均等级": [{"分子（复算质量等级×耕地平差面积）": weighted_sum, "耕地平差面积总和（平方米）": total_area,
                         "平均等级": average, "参与计算图斑数": int(usable.sum())}],
        "导出设置": {"综合指数逐图斑明细上限": int(config.get("max_composite_detail_rows", 10000))},
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path, help="FileGDB、CSV 或 Excel 属性表")
    parser.add_argument("--layer", help="FileGDB 图层名称")
    parser.add_argument("--config", type=Path, default=Path("quality_check_config.json"))
    parser.add_argument("--output", type=Path, default=Path("quality_check_data.json"))
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    result = run_checks(load_frame(args.input, args.layer), config)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(f"已写入检查数据：{args.output}")


if __name__ == "__main__":
    main()
