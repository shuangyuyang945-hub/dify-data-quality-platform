export function mergePolygonErrors(report) {
  const merged = new Map();
  const baseKeys = ["内部标识码", "省", "市", "县", "乡镇", "村"];
  function getRow(item, source, index) {
    const code = item["内部标识码"];
    const key = code == null ? `${source}-${index}` : String(code);
    if (!merged.has(key)) {
      const row = Object.fromEntries(baseKeys.map((name) => [name, item[name] ?? null]));
      row._emptyZero = [];
      row._rangeErrors = [];
      row._memberships = [];
      merged.set(key, row);
    }
    return merged.get(key);
  }

  report["空值和0值"].forEach((item, index) => {
    const row = getRow(item, "空值和0值", index);
    row._emptyZero.push(`${item["字段名称"] ?? item["字段"]}：${item["错误类型"]}`);
  });
  (report["原始指标范围异常"] || []).forEach((item, index) => {
    const row = getRow(item, "原始指标范围异常", index);
    row._rangeErrors.push(item["错误说明"] ?? `${item["指标名称"] ?? item["字段"]}=${item["实际值"]}，正常范围为${item["正常范围"]}`);
  });
  report["隶属度一致性"].forEach((item, index) => {
    const row = getRow(item, "隶属度一致性", index);
    row._memberships.push(
      `${item["字段"]}（字段值=${item["取值"] ?? "空"}，计算值=${item["参与计算取值"] ?? item["取值"] ?? "空"}，期望=${item["期望隶属度"] ?? "无法复算"}，实际=${item["实际隶属度"] ?? "空"}，差值=${item["差值"] ?? "-"}，允许绝对差值≤${item["允许最大差值"] ?? "-"}）`
    );
  });
  report["质地构型组合"].forEach((item, index) => {
    const row = getRow(item, "质地构型组合", index);
    row["质地构型错误"] = `${item["耕层质地"]} / ${item["质地构型"]}`;
  });
  const compositeLimit = Math.max(0, Number(report["导出设置"]?.["综合指数逐图斑明细上限"] ?? 10000));
  report["综合指数一致性"].slice(0, compositeLimit).forEach((item, index) => {
    const row = getRow(item, "综合指数一致性", index);
    row["复算综合指数"] = item["复算综合指数"] ?? item["期望综合指数"] ?? null;
    row["属性表综合指数"] = item["属性表综合指数"] ?? item["实际综合指数"] ?? null;
    row["综合指数核验小数位"] = item["核验小数位"] ?? null;
    row["综合指数允许最大差值"] = item["允许最大差值"] ?? null;
    row["综合指数差值"] = item["差值"] ?? null;
    row["综合指数错误说明"] = item["错误说明"] ?? null;
  });
  report["质量等级正确性"].forEach((item, index) => {
    const row = getRow(item, "质量等级正确性", index);
    row["期望质量等级"] = item["期望质量等级"] ?? null;
    row["实际质量等级"] = item["实际质量等级"] ?? null;
    row["质量等级错误说明"] = item["错误说明"] ?? null;
  });

  return [...merged.values()].map((row) => ({
    "内部标识码": row["内部标识码"],
    "省": row["省"], "市": row["市"], "县": row["县"], "乡镇": row["乡镇"], "村": row["村"],
    "空值或0值错误": row._emptyZero.join("；") || null,
    "原始指标范围异常": row._rangeErrors.join("；") || null,
    "隶属度错误数": row._memberships.length,
    "隶属度错误详情": row._memberships.join("；") || null,
    "质地构型错误": row["质地构型错误"] ?? null,
    "复算综合指数": row["复算综合指数"] ?? null,
    "属性表综合指数": row["属性表综合指数"] ?? null,
    "综合指数核验小数位": row["综合指数核验小数位"] ?? null,
    "综合指数允许最大差值": row["综合指数允许最大差值"] ?? null,
    "综合指数差值": row["综合指数差值"] ?? null,
    "综合指数错误说明": row["综合指数错误说明"] ?? null,
    "期望质量等级": row["期望质量等级"] ?? null,
    "实际质量等级": row["实际质量等级"] ?? null,
    "质量等级错误说明": row["质量等级错误说明"] ?? null,
  })).sort((a, b) => Number(a["内部标识码"] ?? 0) - Number(b["内部标识码"] ?? 0));
}
