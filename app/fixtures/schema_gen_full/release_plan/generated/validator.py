# GENERATED from digest 9d1c8fa19486ad9ec34fed07941fecc536fdb466567f7d8f44fd75b988249980 DO NOT EDIT
"""Generated validator for nf-generated:release-plan. DO NOT EDIT."""
import re

SOURCE_DIGEST = '9d1c8fa19486ad9ec34fed07941fecc536fdb466567f7d8f44fd75b988249980'
SCHEMA_ID = 'nf-generated:release-plan'
SCHEMA_VERSION = '2.0.0'
SCHEMA = {'$defs': {'Attachment': {'additionalProperties': False, 'description': '发布附件。', 'properties': {'filename': {'maxLength': 80, 'minLength': 1, 'pattern': '^[A-Za-z0-9._-]+$', 'title': '文件名', 'type': 'string'}, 'public': {'default': False, 'title': '公开', 'type': 'boolean'}, 'size': {'maximum': 1048576, 'minimum': 0, 'title': '字节数', 'type': 'integer'}}, 'required': ['filename'], 'title': '附件', 'type': 'object'}, 'Person': {'additionalProperties': False, 'description': '负责人/审核人信息。', 'properties': {'email': {'format': 'email', 'title': '邮箱', 'type': 'string'}, 'mentor': {'anyOf': [{'type': 'null'}, {'$ref': '#/$defs/Person'}], 'title': '导师'}, 'name': {'maxLength': 40, 'minLength': 2, 'title': '姓名', 'type': 'string'}}, 'required': ['name'], 'title': '人员', 'type': 'object'}, 'TreeNode': {'additionalProperties': False, 'description': '递归分类树节点。', 'properties': {'children': {'items': {'$ref': '#/$defs/TreeNode'}, 'maxItems': 5, 'title': '子节点', 'type': 'array'}, 'name': {'maxLength': 40, 'minLength': 1, 'title': '节点名', 'type': 'string'}}, 'required': ['name'], 'title': '树节点', 'type': 'object'}}, '$id': 'nf-generated:release-plan', '$schema': 'https://json-schema.org/draft/2020-12/schema', 'additionalProperties': False, 'description': 'V7-81 完整方言示例：number/array/嵌套 object/$defs 递归 $ref/oneOf/anyOf/allOf/format/约束/默认/示例。', 'examples': [{'attachments': [{'filename': 'notes.txt', 'public': True, 'size': 1200}], 'author': {'name': 'Bob', 'prefs': {'digest': False, 'timezone': 'Asia/Shanghai'}, 'profile': 'https://example.com/bob'}, 'badge': 'REL-20', 'billing': {'city': 'Beijing', 'country': 'CN', 'line_items': [{'qty': 2, 'sku': 'A-1'}], 'postal_code': '100000'}, 'contact': {'kind': 'email', 'value': 'contact@example.com'}, 'created_at': '2026-12-20T10:30:00+08:00', 'daily_time': '09:00:00+08:00', 'email': 'release@example.com', 'external_id': '123e4567-e89b-12d3-a456-426614174001', 'host': 'release.example.com', 'ip_address': '192.168.1.10', 'ipv6_address': '2001:db8::1', 'labels': {'area': 'platform'}, 'launch_date': '2026-12-20', 'match_rule': '^[a-z]+$', 'matrix': [[1, 2], [3, 4]], 'notify': ['@alice', 'bob'], 'nullable_note': None, 'owner': {'email': 'alice@example.com', 'mentor': None, 'name': 'Alice'}, 'priority': 2, 'request_id': '123e4567-e89b-12d3-a456-426614174000', 'schema_version': 'v2', 'scores': {'quality': 95, 'speed': 80}, 'slug': 'xingqiao-2-0', 'status': 'active', 'tags': ['release', 'web'], 'title': '星桥 2.0 发布计划', 'tree': {'children': [{'children': [], 'name': 'child'}], 'name': 'root'}, 'website': 'https://example.com/releases/2.0', 'weight': 3.75}, {'badge': 'ABC-12', 'billing': {'city': 'NYC', 'country': 'US'}, 'contact': {'kind': 'phone', 'value': '+86 10 12345678'}, 'email': 'min@example.com', 'external_id': 42, 'labels': {'x': 'y'}, 'matrix': [[0]], 'notify': ['@team'], 'priority': 5, 'schema_version': 'v2', 'scores': {'a': 1}, 'slug': 'min-plan', 'status': 'draft', 'tags': ['min'], 'title': '最小发布计划', 'tree': {'name': 'root'}, 'weight': 1.5}], 'properties': {'attachments': {'description': '最多 3 个附件对象。', 'items': {'$ref': '#/$defs/Attachment'}, 'maxItems': 3, 'title': '附件', 'type': 'array', 'x-form': {'order': 210, 'section': '内容设置'}}, 'author': {'additionalProperties': False, 'description': '嵌套对象（含更深一层 prefs）。', 'properties': {'name': {'maxLength': 40, 'minLength': 1, 'title': '姓名', 'type': 'string'}, 'prefs': {'additionalProperties': False, 'properties': {'digest': {'default': True, 'title': '摘要模式', 'type': 'boolean'}, 'timezone': {'default': 'UTC', 'enum': ['UTC', 'Asia/Shanghai'], 'title': '时区', 'type': 'string'}}, 'title': '偏好', 'type': 'object', 'x-form': {'section': '偏好设置'}}, 'profile': {'format': 'uri', 'title': '主页', 'type': 'string'}}, 'required': ['name'], 'title': '作者信息', 'type': 'object', 'x-form': {'order': 310, 'section': '责任信息'}}, 'badge': {'allOf': [{'minLength': 4, 'type': 'string'}, {'pattern': '^[A-Z]{3}-[0-9]{2}$', 'type': 'string'}], 'description': 'allOf 标量约束：至少 4 字符且形如 ABC-12。', 'title': '徽章', 'x-form': {'order': 270, 'section': '内容设置'}}, 'billing': {'allOf': [{'properties': {'country': {'maxLength': 40, 'minLength': 2, 'title': '国家代码', 'type': 'string'}}, 'required': ['country'], 'title': '国家', 'type': 'object'}, {'properties': {'city': {'maxLength': 40, 'minLength': 1, 'title': '城市', 'type': 'string'}, 'line_items': {'items': {'additionalProperties': False, 'properties': {'qty': {'minimum': 1, 'type': 'integer'}, 'sku': {'maxLength': 20, 'minLength': 1, 'type': 'string'}}, 'required': ['sku', 'qty'], 'type': 'object'}, 'minItems': 1, 'title': '行项目', 'type': 'array'}, 'postal_code': {'pattern': '^[0-9A-Za-z-]{3,10}$', 'title': '邮编', 'type': 'string'}}, 'required': ['city'], 'title': '城市', 'type': 'object'}], 'description': 'allOf 合并对象（country + city/postal_code/line_items）。', 'title': '账单信息', 'x-form': {'order': 280, 'section': '内容设置'}}, 'contact': {'description': '邮箱或电话二选一（oneOf 对象分支）。', 'oneOf': [{'additionalProperties': False, 'properties': {'kind': {'const': 'email', 'title': '类型', 'type': 'string'}, 'value': {'format': 'email', 'title': '邮箱', 'type': 'string'}}, 'required': ['kind', 'value'], 'title': '邮箱联系方式', 'type': 'object'}, {'additionalProperties': False, 'properties': {'kind': {'const': 'phone', 'title': '类型', 'type': 'string'}, 'value': {'pattern': '^[0-9+ -]{6,20}$', 'title': '电话', 'type': 'string'}}, 'required': ['kind', 'value'], 'title': '电话联系方式', 'type': 'object'}], 'title': '联系方式', 'x-form': {'order': 250, 'section': '联系信息'}}, 'created_at': {'format': 'date-time', 'title': '创建时间', 'type': 'string', 'x-form': {'order': 140, 'section': '联系信息'}}, 'daily_time': {'format': 'time', 'title': '每日提醒时间', 'type': 'string', 'x-form': {'order': 150, 'section': '联系信息'}}, 'email': {'description': '发布联系邮箱（format=email）。', 'format': 'email', 'title': '联系邮箱', 'type': 'string', 'x-form': {'order': 100, 'section': '联系信息'}}, 'external_id': {'anyOf': [{'format': 'uuid', 'type': 'string'}, {'minimum': 1, 'type': 'integer'}], 'description': 'UUID 或正整数（anyOf）。', 'title': '外部编号', 'x-form': {'order': 260, 'section': '联系信息'}}, 'host': {'format': 'hostname', 'title': '主机名', 'type': 'string', 'x-form': {'order': 190, 'section': '联系信息'}}, 'ip_address': {'format': 'ipv4', 'title': 'IPv4 地址', 'type': 'string', 'x-form': {'order': 170, 'section': '联系信息'}}, 'ipv6_address': {'format': 'ipv6', 'title': 'IPv6 地址', 'type': 'string', 'x-form': {'order': 180, 'section': '联系信息'}}, 'labels': {'additionalProperties': False, 'description': 'patternProperties + additionalProperties=false。', 'patternProperties': {'^[a-z_]+$': {'maxLength': 30, 'minLength': 1, 'type': 'string'}}, 'title': '标签映射', 'type': 'object', 'x-form': {'order': 295, 'section': '内容设置'}}, 'launch_date': {'format': 'date', 'title': '发布日期', 'type': 'string', 'x-form': {'order': 130, 'section': '联系信息'}}, 'match_rule': {'default': '^[a-z]+$', 'format': 'regex', 'title': '匹配规则', 'type': 'string', 'x-form': {'order': 160, 'section': '联系信息'}}, 'matrix': {'description': '1..3 行，每行 1..3 个 0..9 整数。', 'items': {'items': {'maximum': 9, 'minimum': 0, 'type': 'integer'}, 'maxItems': 3, 'minItems': 1, 'type': 'array'}, 'maxItems': 3, 'minItems': 1, 'title': '二维矩阵', 'type': 'array', 'x-form': {'order': 230, 'section': '内容设置'}}, 'notify': {'contains': {'pattern': '^@[a-z]+$', 'type': 'string'}, 'description': '至少一个 @handle，最多 2 个。', 'items': {'type': 'string'}, 'maxContains': 2, 'minContains': 1, 'title': '通知对象', 'type': 'array', 'uniqueItems': True, 'x-form': {'order': 220, 'section': '内容设置'}}, 'nullable_note': {'description': '可空字符串（type 数组）。', 'maxLength': 100, 'title': '可选备注', 'type': ['string', 'null'], 'x-form': {'order': 320, 'section': '责任信息'}}, 'owner': {'$ref': '#/$defs/Person', 'description': '计划负责人（$ref Person）。', 'title': '负责人', 'x-form': {'order': 300, 'section': '责任信息'}}, 'priority': {'default': 3, 'description': '1 最高，5 最低。', 'maximum': 5, 'minimum': 1, 'title': '优先级', 'type': 'integer', 'x-form': {'order': 20, 'section': '基本信息', 'widget': 'number'}}, 'request_id': {'format': 'uuid', 'title': '请求编号', 'type': 'string', 'x-form': {'order': 120, 'section': '联系信息'}}, 'schema_version': {'const': 'v2', 'description': '常量版本标记。', 'title': '版本标记', 'type': 'string', 'x-form': {'order': 50, 'section': '基本信息'}}, 'scores': {'additionalProperties': {'maximum': 100, 'minimum': 0, 'type': 'integer'}, 'description': '动态键（propertyNames）与 additionalProperties schema。', 'maxProperties': 10, 'minProperties': 1, 'propertyNames': {'pattern': '^[a-z][a-z0-9_]{0,15}$', 'type': 'string'}, 'title': '评分表', 'type': 'object', 'x-form': {'order': 290, 'section': '内容设置'}}, 'slug': {'description': 'URL 短标识。', 'maxLength': 32, 'minLength': 3, 'pattern': '^[a-z][a-z0-9-]{2,31}$', 'title': '短标识', 'type': 'string', 'x-form': {'order': 10, 'section': '基本信息', 'widget': 'text'}}, 'status': {'default': 'draft', 'description': '计划状态。', 'enum': ['draft', 'active', 'archived'], 'title': '状态', 'type': 'string', 'x-form': {'options': [{'label': '草稿', 'value': 'draft'}, {'label': '生效', 'value': 'active'}, {'label': '归档', 'value': 'archived'}], 'order': 40, 'section': '基本信息', 'widget': 'select'}}, 'tags': {'default': ['release'], 'description': '1..5 个唯一标签。', 'items': {'maxLength': 16, 'minLength': 1, 'pattern': '^[a-z0-9-]+$', 'type': 'string'}, 'maxItems': 5, 'minItems': 1, 'title': '标签', 'type': 'array', 'uniqueItems': True, 'x-form': {'order': 200, 'section': '内容设置'}}, 'title': {'description': '发布计划标题，2..60 字符。', 'maxLength': 60, 'minLength': 2, 'title': '标题', 'type': 'string', 'x-form': {'order': 0, 'section': '基本信息', 'widget': 'text'}}, 'tree': {'$ref': '#/$defs/TreeNode', 'description': '递归分类树（$ref TreeNode）。', 'title': '分类树', 'x-form': {'order': 240, 'section': '内容设置'}}, 'website': {'format': 'uri', 'title': '官网 URL', 'type': 'string', 'x-form': {'order': 110, 'section': '联系信息'}}, 'weight': {'default': 1.5, 'description': '0.5..99.5，步进 0.25。', 'exclusiveMaximum': 100.0, 'exclusiveMinimum': 0.0, 'maximum': 99.5, 'minimum': 0.5, 'multipleOf': 0.25, 'title': '权重', 'type': 'number', 'x-form': {'order': 30, 'section': '基本信息', 'widget': 'number'}}}, 'required': ['title', 'slug', 'priority', 'status', 'email', 'tags'], 'title': '发布计划（完整方言）', 'type': 'object', 'version': '2.0.0', 'x-schema-dialect': 'full'}

_MAX_DEPTH = 128
_EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")
_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_TIME_RE = re.compile(r"^(\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?(?:[Zz]|([+-])(\d{2}):(\d{2}))$")
_DATETIME_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[Tt](\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?(?:[Zz]|([+-])(\d{2}):(\d{2}))$")
_URI_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:[^\s<>\"\\^{|}]*$")
_URIREF_RE = re.compile(r"^[^\s<>\"\\^{|}]*$")
_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_IPV4_RE = re.compile(r"^(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)$")
_HOST_LABEL_RE = re.compile(r"^[A-Za-z0-9-]+$")
_JSON_POINTER_RE = re.compile(r"^(?:/(?:[^~/]|~[01])*)*$")
_HEX_RE = re.compile(r"^[0-9a-fA-F]{1,4}$")


def _finite(value):
    if isinstance(value, float):
        return value == value and value != float("inf") and value != float("-inf")
    return True


def _type_ok(value, expected):
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        if isinstance(value, bool):
            return False
        if isinstance(value, int):
            return True
        return isinstance(value, float) and _finite(value) and value.is_integer()
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and _finite(value)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "null":
        return value is None
    return True


def _eq(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_eq(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(_eq(a[k], b[k]) for k in a)
    return type(a) is type(b) and a == b


def _pointer_escape(token):
    return str(token).replace("~", "~0").replace("/", "~1")


def _resolve_ref(ref, root):
    if not isinstance(ref, str) or not ref.startswith("#"):
        return None
    ptr = ref[1:]
    if ptr == "":
        return root
    if not ptr.startswith("/"):
        return None
    node = root
    for raw in ptr[1:].split("/"):
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict):
            if token not in node:
                return None
            node = node[token]
        elif isinstance(node, list):
            if not token.isdigit():
                return None
            index = int(token)
            if index >= len(node):
                return None
            node = node[index]
        else:
            return None
    return node


def _decimal_parts(value):
    if isinstance(value, int):
        return value, 0
    text = repr(float(value)).lower()
    sign = 1
    if text.startswith("-"):
        sign = -1
        text = text[1:]
    elif text.startswith("+"):
        text = text[1:]
    exp = 0
    if "e" in text:
        text, etext = text.split("e", 1)
        exp = int(etext)
    if "." in text:
        intpart, frac = text.split(".", 1)
        digits = int(intpart + frac)
        scale = len(frac) - exp
    else:
        digits = int(text)
        scale = -exp
    return sign * digits, scale


def _multiple_of(value, divisor):
    if isinstance(divisor, bool) or divisor == 0:
        return False
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        a, sa = _decimal_parts(value)
        b, sb = _decimal_parts(divisor)
    except (ValueError, OverflowError):
        return False
    if b == 0:
        return False
    if sb >= sa:
        if sb - sa > 400:
            return False
        num = a * (10 ** (sb - sa))
        den = b
    else:
        if sa - sb > 400:
            return False
        num = a
        den = b * (10 ** (sa - sb))
    if den < 0:
        num, den = -num, -den
    return num % den == 0


def _valid_date(year, month, day):
    if month < 1 or month > 12 or day < 1:
        return False
    days = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
    if month == 2 and ((year % 4 == 0 and year % 100 != 0) or year % 400 == 0):
        return day <= 29
    return day <= days[month - 1]


def _valid_time_parts(hour, minute, second, off_hour, off_minute):
    if hour > 23 or minute > 59 or second > 60:
        return False
    if off_hour > 23 or off_minute > 59:
        return False
    return True


def _valid_time_text(value):
    m = _TIME_RE.match(value)
    if not m:
        return False
    oh = int(m.group(6)) if m.group(6) is not None else 0
    om = int(m.group(7)) if m.group(7) is not None else 0
    return _valid_time_parts(int(m.group(1)), int(m.group(2)), int(m.group(3)), oh, om)


def _ipv6_group_ok(text):
    return _HEX_RE.match(text) is not None


def _ipv6_ok(value):
    if not value or "%" in value:
        return False
    if ":::" in value or value.count("::") > 1:
        return False
    if "." in value:
        idx = value.rfind(":")
        if idx < 0:
            return False
        ip = value[idx + 1:]
        if not _IPV4_RE.match(ip):
            return False
        octets = [int(x) for x in ip.split(".")]
        hex_tail = "%x:%x" % ((octets[0] << 8) + octets[1], (octets[2] << 8) + octets[3])
        value = value[:idx + 1] + hex_tail
    if "::" in value:
        left, right = value.split("::", 1)
        lgroups = left.split(":") if left else []
        rgroups = right.split(":") if right else []
        groups = lgroups + rgroups
        if any(not _ipv6_group_ok(g) for g in groups):
            return False
        return len(groups) < 8
    groups = value.split(":")
    return len(groups) == 8 and all(_ipv6_group_ok(g) for g in groups)


def _hostname_ok(value):
    if not value or len(value) > 253:
        return False
    text = value[:-1] if value.endswith(".") else value
    if not text:
        return False
    for label in text.split("."):
        if not label or len(label) > 63:
            return False
        if label[0] == "-" or label[-1] == "-":
            return False
        if _HOST_LABEL_RE.match(label) is None:
            return False
    return True


def _format_ok(value, fmt):
    if fmt == "email":
        if len(value) > 254 or _EMAIL_RE.match(value) is None:
            return False
        local = value.rsplit("@", 1)[0]
        return 0 < len(local) <= 64
    if fmt == "date":
        m = _DATE_RE.match(value)
        return bool(m) and _valid_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    if fmt == "time":
        return _valid_time_text(value)
    if fmt == "date-time":
        m = _DATETIME_RE.match(value)
        if not m:
            return False
        if not _valid_date(int(m.group(1)), int(m.group(2)), int(m.group(3))):
            return False
        oh = int(m.group(9)) if m.group(9) is not None else 0
        om = int(m.group(10)) if m.group(10) is not None else 0
        return _valid_time_parts(int(m.group(4)), int(m.group(5)), int(m.group(6)), oh, om)
    if fmt == "uri":
        return _URI_RE.match(value) is not None
    if fmt == "uri-reference":
        return _URIREF_RE.match(value) is not None
    if fmt == "uuid":
        return _UUID_RE.match(value) is not None
    if fmt == "regex":
        try:
            re.compile(value)
        except re.error:
            return False
        return True
    if fmt == "ipv4":
        return _IPV4_RE.match(value) is not None
    if fmt == "ipv6":
        return _ipv6_ok(value)
    if fmt == "hostname":
        return _hostname_ok(value)
    if fmt == "json-pointer":
        return _JSON_POINTER_RE.match(value) is not None
    return True


def _validate_node(spec, value, path, errors, root, depth):
    def add(keyword, message):
        errors.append({"path": path, "keyword": keyword, "message": message})

    if depth > _MAX_DEPTH:
        add("depth", "递归校验深度超过上限 %d" % _MAX_DEPTH)
        return
    if not isinstance(spec, dict):
        add("schema", "schema 节点必须是对象")
        return
    if "$ref" in spec:
        target = _resolve_ref(spec["$ref"], root)
        if target is None:
            add("$ref", "无法解析 $ref: " + str(spec["$ref"]))
            return
        _validate_node(target, value, path, errors, root, depth + 1)
        return
    if "type" in spec:
        expected = spec["type"]
        if isinstance(expected, str):
            allowed = [expected]
        elif isinstance(expected, list):
            allowed = expected
        else:
            allowed = []
        if not any(_type_ok(value, item) for item in allowed):
            add("type", "值必须是 " + "|".join(str(x) for x in allowed))
    if "const" in spec and not _eq(value, spec["const"]):
        add("const", "值必须等于 const 常量")
    if "enum" in spec and not any(_eq(value, choice) for choice in spec["enum"]):
        add("enum", "值不在 enum 中")
    if isinstance(value, str):
        length = len(value)
        if "minLength" in spec and length < spec["minLength"]:
            add("minLength", "字符串长度 %d 小于 minLength=%d" % (length, spec["minLength"]))
        if "maxLength" in spec and length > spec["maxLength"]:
            add("maxLength", "字符串长度 %d 大于 maxLength=%d" % (length, spec["maxLength"]))
        if "pattern" in spec and re.search(spec["pattern"], value) is None:
            add("pattern", "字符串不匹配 pattern=%s" % spec["pattern"])
        if "format" in spec and not _format_ok(value, spec["format"]):
            add("format", "字符串不满足 format=%s" % spec["format"])
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in spec and value < spec["minimum"]:
            add("minimum", "数值 %s 小于 minimum=%s" % (value, spec["minimum"]))
        if "maximum" in spec and value > spec["maximum"]:
            add("maximum", "数值 %s 大于 maximum=%s" % (value, spec["maximum"]))
        if "exclusiveMinimum" in spec and not value > spec["exclusiveMinimum"]:
            add("exclusiveMinimum", "数值 %s 必须大于 exclusiveMinimum=%s" % (value, spec["exclusiveMinimum"]))
        if "exclusiveMaximum" in spec and not value < spec["exclusiveMaximum"]:
            add("exclusiveMaximum", "数值 %s 必须小于 exclusiveMaximum=%s" % (value, spec["exclusiveMaximum"]))
        if "multipleOf" in spec and not _multiple_of(value, spec["multipleOf"]):
            add("multipleOf", "数值 %s 不是 multipleOf=%s 的整数倍" % (value, spec["multipleOf"]))
    if isinstance(value, list):
        if "minItems" in spec and len(value) < spec["minItems"]:
            add("minItems", "数组长度 %d 小于 minItems=%d" % (len(value), spec["minItems"]))
        if "maxItems" in spec and len(value) > spec["maxItems"]:
            add("maxItems", "数组长度 %d 大于 maxItems=%d" % (len(value), spec["maxItems"]))
        if spec.get("uniqueItems") is True:
            duplicate = None
            for i in range(len(value)):
                for j in range(i + 1, len(value)):
                    if _eq(value[i], value[j]):
                        duplicate = (i, j)
                        break
                if duplicate is not None:
                    break
            if duplicate is not None:
                add("uniqueItems", "数组元素必须唯一（索引 %d 与 %d 重复）" % duplicate)
        if "items" in spec:
            for i, item in enumerate(value):
                _validate_node(spec["items"], item, path + "/" + str(i), errors, root, depth + 1)
        if "contains" in spec:
            count = 0
            for item in value:
                if _is_valid_sub(spec["contains"], item, root, depth + 1):
                    count += 1
            minc = spec.get("minContains", 1)
            maxc = spec.get("maxContains")
            if count < minc:
                keyword = "minContains" if "minContains" in spec else "contains"
                add(keyword, "数组满足 contains 的元素数 %d 小于 %d" % (count, minc))
            if maxc is not None and count > maxc:
                add("maxContains", "数组满足 contains 的元素数 %d 大于 maxContains=%d" % (count, maxc))
    if isinstance(value, dict):
        props = spec.get("properties") or {}
        required = spec.get("required") or []
        for name in required:
            if name not in value:
                errors.append({"path": path + "/" + _pointer_escape(name), "keyword": "required",
                               "message": "缺少必填字段: " + str(name)})
        if "minProperties" in spec and len(value) < spec["minProperties"]:
            add("minProperties", "对象属性数 %d 小于 minProperties=%d" % (len(value), spec["minProperties"]))
        if "maxProperties" in spec and len(value) > spec["maxProperties"]:
            add("maxProperties", "对象属性数 %d 大于 maxProperties=%d" % (len(value), spec["maxProperties"]))
        patterns = spec.get("patternProperties") or {}
        name_schema = spec.get("propertyNames")
        extra_schema = spec.get("additionalProperties")
        for name in sorted(value.keys()):
            child = path + "/" + _pointer_escape(name)
            if name_schema is not None and not _is_valid_sub(name_schema, name, root, depth + 1):
                add("propertyNames", "属性名 %s 不满足 propertyNames" % name)
            matched = False
            if name in props:
                matched = True
                _validate_node(props[name], value[name], child, errors, root, depth + 1)
            for pattern in patterns:
                if re.search(pattern, name) is not None:
                    matched = True
                    _validate_node(patterns[pattern], value[name], child, errors, root, depth + 1)
            if not matched and extra_schema is not None:
                if extra_schema is False:
                    errors.append({"path": child, "keyword": "additionalProperties",
                                   "message": "不允许的额外字段: " + str(name)})
                elif isinstance(extra_schema, dict):
                    _validate_node(extra_schema, value[name], child, errors, root, depth + 1)
    for part in spec.get("allOf", []):
        _validate_node(part, value, path, errors, root, depth + 1)
    if "anyOf" in spec:
        if not any(_is_valid_sub(part, value, root, depth + 1) for part in spec["anyOf"]):
            add("anyOf", "值不满足 anyOf 的任何分支")
    if "oneOf" in spec:
        count = sum(1 for part in spec["oneOf"] if _is_valid_sub(part, value, root, depth + 1))
        if count != 1:
            add("oneOf", "值必须恰好匹配 oneOf 的 1 个分支（实际 %d）" % count)


def _is_valid_sub(spec, value, root, depth):
    probe = []
    _validate_node(spec, value, "", probe, root, depth + 1)
    return not probe


def _validate_subschema(root, spec, value):
    errors = []
    _validate_node(spec, value, "", errors, root, 0)
    return errors


def validate(obj):
    return _validate_subschema(SCHEMA, SCHEMA, obj)


def is_valid(obj):
    return not validate(obj)


def errors(obj):
    return validate(obj)
