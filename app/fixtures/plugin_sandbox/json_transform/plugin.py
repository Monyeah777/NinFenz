"""json_transform 样例插件：把 values 每个整数乘 scale 并求和（纯整数，canonical JSON）。"""


def run(request):
    if not isinstance(request, dict):
        raise TypeError("request 必须是对象")
    values = request.get("values")
    scale = request.get("scale", 1)
    if not isinstance(values, list) or not all(isinstance(v, int) and not isinstance(v, bool) for v in values):
        raise TypeError("request.values 必须是整数数组")
    if not isinstance(scale, int) or isinstance(scale, bool):
        raise TypeError("request.scale 必须是整数")
    scaled = [value * scale for value in values]
    return {"scaled": scaled, "sum": sum(scaled), "count": len(scaled), "scale": scale}
