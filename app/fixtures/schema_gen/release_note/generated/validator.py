# GENERATED from digest 32ec8969d495a8191f5861c4756bc07119075fb4dd0ce10fc0bc14b1894ded69 DO NOT EDIT
"""Generated validator for nf-generated:release-note. DO NOT EDIT."""
import re

SOURCE_DIGEST = '32ec8969d495a8191f5861c4756bc07119075fb4dd0ce10fc0bc14b1894ded69'
SCHEMA_ID = 'nf-generated:release-note'
SCHEMA_VERSION = '1.0.0'
SCHEMA = {'$id': 'nf-generated:release-note', '$schema': 'https://json-schema.org/draft/2020-12/schema', 'additionalProperties': False, 'description': '面向星桥 3.0 发布说明的结构化表单：一份声明式 schema 生成类型、校验器、表单与文档。', 'examples': [{'pinned': True, 'priority': 2, 'slug': 'xingqiao-3-0', 'status': 'final', 'summary': '检索更快，协作更稳，离线可用。', 'title': '星桥 3.0 发布说明'}], 'properties': {'pinned': {'default': False, 'description': '是否在发布列表置顶。', 'title': '置顶', 'type': 'boolean', 'x-form': {'order': 60, 'section': '发布选项', 'widget': 'checkbox'}}, 'priority': {'default': 3, 'description': '1（最高）到 5（最低）。', 'maximum': 5, 'minimum': 1, 'title': '优先级', 'type': 'integer', 'x-form': {'order': 40, 'section': '内容设置', 'widget': 'number'}}, 'slug': {'description': '小写字母开头，仅小写字母/数字/连字符。', 'maxLength': 32, 'minLength': 3, 'pattern': '^[a-z][a-z0-9-]{2,31}$', 'title': '短标识', 'type': 'string', 'x-form': {'order': 20, 'section': '基本信息', 'widget': 'text'}}, 'status': {'default': 'draft', 'description': '发布状态。', 'enum': ['draft', 'review', 'final'], 'title': '状态', 'type': 'string', 'x-form': {'options': [{'label': '草稿', 'value': 'draft'}, {'label': '待审', 'value': 'review'}, {'label': '定稿', 'value': 'final'}], 'order': 30, 'section': '基本信息', 'widget': 'select'}}, 'summary': {'description': '可选的发布摘要。', 'maxLength': 200, 'title': '摘要', 'type': 'string', 'x-form': {'label': '发布摘要', 'order': 50, 'section': '内容设置', 'widget': 'textarea'}}, 'title': {'description': '发布说明标题，2..60 字符。', 'maxLength': 60, 'minLength': 2, 'title': '标题', 'type': 'string', 'x-form': {'order': 10, 'section': '基本信息', 'widget': 'text'}}}, 'required': ['title', 'slug', 'status'], 'title': '发布说明表单', 'type': 'object', 'version': '1.0.0'}

def _type_ok(value, expected):
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    return False


def _pointer_escape(token):
    return str(token).replace("~", "~0").replace("/", "~1")


def _eq(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    return type(a) is type(b) and a == b


def validate(obj):
    errors = []

    def add(path, kw, message):
        errors.append({"path": path, "keyword": kw, "message": message})

    if not isinstance(obj, dict):
        add("", "type", "值必须是 object")
        return errors
    props = SCHEMA["properties"]
    for name in SCHEMA.get("required", []):
        if name not in obj:
            add("/" + _pointer_escape(name), "required", "缺少必填字段: " + name)
    for name, spec in props.items():
        if name not in obj:
            continue
        value = obj[name]
        path = "/" + _pointer_escape(name)
        expected = spec["type"]
        if not _type_ok(value, expected):
            add(path, "type", "字段 %s 必须是 %s" % (name, expected))
            continue
        if expected == "string":
            if "minLength" in spec and len(value) < spec["minLength"]:
                add(path, "minLength", "字段 %s 长度 %d 小于 minLength=%d" % (name, len(value), spec["minLength"]))
            if "maxLength" in spec and len(value) > spec["maxLength"]:
                add(path, "maxLength", "字段 %s 长度 %d 大于 maxLength=%d" % (name, len(value), spec["maxLength"]))
            if "pattern" in spec and re.search(spec["pattern"], value) is None:
                add(path, "pattern", "字段 %s 不匹配 pattern=%s" % (name, spec["pattern"]))
        elif expected == "integer":
            if "minimum" in spec and value < spec["minimum"]:
                add(path, "minimum", "字段 %s 值 %d 小于 minimum=%d" % (name, value, spec["minimum"]))
            if "maximum" in spec and value > spec["maximum"]:
                add(path, "maximum", "字段 %s 值 %d 大于 maximum=%d" % (name, value, spec["maximum"]))
        if "enum" in spec and not any(_eq(value, choice) for choice in spec["enum"]):
            add(path, "enum", "字段 %s 的值不在 enum 中" % name)
    for name in sorted(obj.keys()):
        if name not in props:
            add("/" + _pointer_escape(name), "additionalProperties", "不允许的额外字段: " + str(name))
    return errors


def is_valid(obj):
    return not validate(obj)


def errors(obj):
    return validate(obj)
