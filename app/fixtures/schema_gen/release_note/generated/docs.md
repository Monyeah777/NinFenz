<!-- GENERATED from digest 32ec8969d495a8191f5861c4756bc07119075fb4dd0ce10fc0bc14b1894ded69 DO NOT EDIT -->
# 发布说明表单

- schema: `nf-declarative-schema/1`
- $id: `nf-generated:release-note`
- version: `1.0.0`
- source_digest: `32ec8969d495a8191f5861c4756bc07119075fb4dd0ce10fc0bc14b1894ded69`

面向星桥 3.0 发布说明的结构化表单：一份声明式 schema 生成类型、校验器、表单与文档。

## 字段表

| 字段 | 标签 | 类型 | 必填 | 分组 | 约束 | 默认 | 说明 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `title` | 标题 | string | 是 | 基本信息 | minLength=2; maxLength=60 | — | 发布说明标题，2..60 字符。 |
| `slug` | 短标识 | string | 是 | 基本信息 | pattern=`^[a-z][a-z0-9-]{2,31}$`; minLength=3; maxLength=32 | — | 小写字母开头，仅小写字母/数字/连字符。 |
| `status` | 状态 | string | 是 | 基本信息 | enum='draft' / 'review' / 'final' | "draft" | 发布状态。 |
| `priority` | 优先级 | integer | 否 | 内容设置 | minimum=1; maximum=5 | 3 | 1（最高）到 5（最低）。 |
| `summary` | 发布摘要 | string | 否 | 内容设置 | maxLength=200 | — | 可选的发布摘要。 |
| `pinned` | 置顶 | boolean | 否 | 发布选项 | — | false | 是否在发布列表置顶。 |

## 表单分组

- **基本信息**: `title`, `slug`, `status`
- **内容设置**: `priority`, `summary`
- **发布选项**: `pinned`

## 约束（机器可读）

```json
{
  "title": {
    "type": "string",
    "required": true,
    "section": "基本信息",
    "widget": "text",
    "constraints": {
      "minLength": 2,
      "maxLength": 60
    }
  },
  "slug": {
    "type": "string",
    "required": true,
    "section": "基本信息",
    "widget": "text",
    "constraints": {
      "minLength": 3,
      "maxLength": 32,
      "pattern": "^[a-z][a-z0-9-]{2,31}$"
    }
  },
  "status": {
    "type": "string",
    "required": true,
    "section": "基本信息",
    "widget": "select",
    "constraints": {
      "enum": [
        "draft",
        "review",
        "final"
      ]
    }
  },
  "priority": {
    "type": "integer",
    "required": false,
    "section": "内容设置",
    "widget": "number",
    "constraints": {
      "minimum": 1,
      "maximum": 5
    }
  },
  "summary": {
    "type": "string",
    "required": false,
    "section": "内容设置",
    "widget": "textarea",
    "constraints": {
      "maxLength": 200
    }
  },
  "pinned": {
    "type": "boolean",
    "required": false,
    "section": "发布选项",
    "widget": "checkbox",
    "constraints": {}
  }
}
```

## 示例

### 示例 1

```json
{
  "pinned": true,
  "priority": 2,
  "slug": "xingqiao-3-0",
  "status": "final",
  "summary": "检索更快，协作更稳，离线可用。",
  "title": "星桥 3.0 发布说明"
}
```
