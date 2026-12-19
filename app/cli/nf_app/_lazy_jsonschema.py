"""冷启动惰性 jsonschema 门面：仅在真正校验时才导入 jsonschema。

命令行 `import nf_app.cli` 不应为 help/capability 投影加载昂贵的 jsonschema。
所有构造/check_schema 都委托给真实 Draft202012Validator；SchemaError 用工厂在
except 求值时按需导入，保持异常类型一致。
"""
from __future__ import annotations


class _LazyDraft202012Validator:
    def __new__(cls, *args, **kwargs):
        from jsonschema import Draft202012Validator
        return Draft202012Validator(*args, **kwargs)

    @classmethod
    def check_schema(cls, *args, **kwargs):
        from jsonschema import Draft202012Validator
        return Draft202012Validator.check_schema(*args, **kwargs)


Draft202012Validator = _LazyDraft202012Validator


def schema_error():
    from jsonschema.exceptions import SchemaError
    return SchemaError
