<!-- GENERATED from digest 9d1c8fa19486ad9ec34fed07941fecc536fdb466567f7d8f44fd75b988249980 DO NOT EDIT -->
# 发布计划（完整方言）

- schema: `nf-declarative-schema/1`
- dialect: `full`
- $id: `nf-generated:release-plan`
- version: `2.0.0`
- source_digest: `9d1c8fa19486ad9ec34fed07941fecc536fdb466567f7d8f44fd75b988249980`

V7-81 完整方言示例：number/array/嵌套 object/$defs 递归 $ref/oneOf/anyOf/allOf/format/约束/默认/示例。

## 字段表

| 字段 | 标签 | 类型 | 必填 | 分组 | 约束 | 默认 | 说明 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `title` | 标题 | string | 是 | 基本信息 | minLength=2; maxLength=60 | — | 发布计划标题，2..60 字符。 |
| `slug` | 短标识 | string | 是 | 基本信息 | pattern=`^[a-z][a-z0-9-]{2,31}$`; minLength=3; maxLength=32 | — | URL 短标识。 |
| `priority` | 优先级 | integer | 是 | 基本信息 | minimum=1; maximum=5 | 3 | 1 最高，5 最低。 |
| `weight` | 权重 | number | 否 | 基本信息 | minimum=0.5; maximum=99.5; exclusiveMinimum=0.0; exclusiveMaximum=100.0; multipleOf=0.25 | 1.5 | 0.5..99.5，步进 0.25。 |
| `status` | 状态 | string | 是 | 基本信息 | enum='draft' / 'active' / 'archived' | "draft" | 计划状态。 |
| `schema_version` | 版本标记 | string | 否 | 基本信息 | const='v2' | — | 常量版本标记。 |
| `email` | 联系邮箱 | string | 是 | 联系信息 | format=email | — | 发布联系邮箱（format=email）。 |
| `website` | 官网 URL | string | 否 | 联系信息 | format=uri | — | — |
| `request_id` | 请求编号 | string | 否 | 联系信息 | format=uuid | — | — |
| `launch_date` | 发布日期 | string | 否 | 联系信息 | format=date | — | — |
| `created_at` | 创建时间 | string | 否 | 联系信息 | format=date-time | — | — |
| `daily_time` | 每日提醒时间 | string | 否 | 联系信息 | format=time | — | — |
| `match_rule` | 匹配规则 | string | 否 | 联系信息 | format=regex | "^[a-z]+$" | — |
| `ip_address` | IPv4 地址 | string | 否 | 联系信息 | format=ipv4 | — | — |
| `ipv6_address` | IPv6 地址 | string | 否 | 联系信息 | format=ipv6 | — | — |
| `host` | 主机名 | string | 否 | 联系信息 | format=hostname | — | — |
| `tags` | 标签 | array | 是 | 内容设置 | minItems=1; maxItems=5; uniqueItems=true | ["release"] | 1..5 个唯一标签。 |
| `tags[]` | 数组元素 | string | 否 | — | pattern=`^[a-z0-9-]+$`; minLength=1; maxLength=16 | — | — |
| `attachments` | 附件 | array | 否 | 内容设置 | maxItems=3 | — | 最多 3 个附件对象。 |
| `attachments[]` | 数组元素 | object | 否 | — | — | — | 发布附件。 |
| `attachments[].filename` | 文件名 | string | 是 | General | pattern=`^[A-Za-z0-9._-]+$`; minLength=1; maxLength=80 | — | — |
| `attachments[].public` | 公开 | boolean | 否 | General | — | false | — |
| `attachments[].size` | 字节数 | integer | 否 | General | minimum=0; maximum=1048576 | — | — |
| `notify` | 通知对象 | array | 否 | 内容设置 | uniqueItems=true; minContains=1; maxContains=2 | — | 至少一个 @handle，最多 2 个。 |
| `notify[]` | 数组元素 | string | 否 | — | — | — | — |
| `matrix` | 二维矩阵 | array | 否 | 内容设置 | minItems=1; maxItems=3 | — | 1..3 行，每行 1..3 个 0..9 整数。 |
| `matrix[]` | 数组元素 | array | 否 | — | minItems=1; maxItems=3 | — | — |
| `matrix[][]` | 数组元素 | integer | 否 | — | minimum=0; maximum=9 | — | — |
| `tree` | 分类树 | object | 否 | 内容设置 | — | — | 递归分类树（$ref TreeNode）。 |
| `tree.children` | 子节点 | array | 否 | General | maxItems=5 | — | — |
| `tree.children[]` | 数组元素 | object | 否 | — | — | — | 递归分类树节点。 |
| `tree.name` | 节点名 | string | 是 | General | minLength=1; maxLength=40 | — | — |
| `contact` | 联系方式 | oneOf | 否 | 联系信息 | — | — | 邮箱或电话二选一（oneOf 对象分支）。 |
| `contact<variant 1>` | 分支 1 | object | 否 | — | — | — | — |
| `contact<variant 1>.kind` | 类型 | string | 是 | General | const='email' | — | — |
| `contact<variant 1>.value` | 邮箱 | string | 是 | General | format=email | — | — |
| `contact<variant 2>` | 分支 2 | object | 否 | — | — | — | — |
| `contact<variant 2>.kind` | 类型 | string | 是 | General | const='phone' | — | — |
| `contact<variant 2>.value` | 电话 | string | 是 | General | pattern=`^[0-9+ -]{6,20}$` | — | — |
| `external_id` | 外部编号 | anyOf | 否 | 联系信息 | — | — | UUID 或正整数（anyOf）。 |
| `external_id<variant 1>` | 分支 1 | string | 否 | — | format=uuid | — | — |
| `external_id<variant 2>` | 分支 2 | integer | 否 | — | minimum=1 | — | — |
| `badge` | 徽章 | string | 否 | 内容设置 | pattern=`^[A-Z]{3}-[0-9]{2}$`; minLength=4 | — | allOf 标量约束：至少 4 字符且形如 ABC-12。 |
| `badge<allOf 1>` | allOf 1 | string | 否 | — | minLength=4 | — | — |
| `badge<allOf 2>` | allOf 2 | string | 否 | — | pattern=`^[A-Z]{3}-[0-9]{2}$` | — | — |
| `billing` | 账单信息 | object | 否 | 内容设置 | — | — | allOf 合并对象（country + city/postal_code/line_items）。 |
| `billing.country` | 国家代码 | string | 是 | General | minLength=2; maxLength=40 | — | — |
| `billing.city` | 城市 | string | 是 | General | minLength=1; maxLength=40 | — | — |
| `billing.line_items` | 行项目 | array | 否 | General | minItems=1 | — | — |
| `billing.line_items[]` | 数组元素 | object | 否 | — | — | — | — |
| `billing.line_items[].qty` | qty | integer | 是 | General | minimum=1 | — | — |
| `billing.line_items[].sku` | sku | string | 是 | General | minLength=1; maxLength=20 | — | — |
| `billing.postal_code` | 邮编 | string | 否 | General | pattern=`^[0-9A-Za-z-]{3,10}$` | — | — |
| `billing<allOf 1>` | allOf 1 | object | 否 | — | — | — | — |
| `billing<allOf 1>.country` | 国家代码 | string | 是 | General | minLength=2; maxLength=40 | — | — |
| `billing<allOf 2>` | allOf 2 | object | 否 | — | — | — | — |
| `billing<allOf 2>.city` | 城市 | string | 是 | General | minLength=1; maxLength=40 | — | — |
| `billing<allOf 2>.line_items` | 行项目 | array | 否 | General | minItems=1 | — | — |
| `billing<allOf 2>.line_items[]` | 数组元素 | object | 否 | — | — | — | — |
| `billing<allOf 2>.line_items[].qty` | qty | integer | 是 | General | minimum=1 | — | — |
| `billing<allOf 2>.line_items[].sku` | sku | string | 是 | General | minLength=1; maxLength=20 | — | — |
| `billing<allOf 2>.postal_code` | 邮编 | string | 否 | General | pattern=`^[0-9A-Za-z-]{3,10}$` | — | — |
| `scores` | 评分表 | object | 否 | 内容设置 | minProperties=1; maxProperties=10 | — | 动态键（propertyNames）与 additionalProperties schema。 |
| `labels` | 标签映射 | object | 否 | 内容设置 | — | — | patternProperties + additionalProperties=false。 |
| `owner` | 负责人 | object | 否 | 责任信息 | — | — | 计划负责人（$ref Person）。 |
| `owner.email` | 邮箱 | string | 否 | General | format=email | — | — |
| `owner.mentor` | 导师 | anyOf | 否 | General | — | — | 负责人/审核人信息。 |
| `owner.mentor<variant 1>` | 分支 1 | null | 否 | — | — | — | — |
| `owner.mentor<variant 2>` | 分支 2 | object | 否 | — | — | — | 负责人/审核人信息。 |
| `owner.name` | 姓名 | string | 是 | General | minLength=2; maxLength=40 | — | — |
| `author` | 作者信息 | object | 否 | 责任信息 | — | — | 嵌套对象（含更深一层 prefs）。 |
| `author.name` | 姓名 | string | 是 | General | minLength=1; maxLength=40 | — | — |
| `author.prefs` | 偏好 | object | 否 | 偏好设置 | — | — | — |
| `author.prefs.digest` | 摘要模式 | boolean | 否 | General | — | true | — |
| `author.prefs.timezone` | 时区 | string | 否 | General | enum='UTC' / 'Asia/Shanghai' | "UTC" | — |
| `author.profile` | 主页 | string | 否 | General | format=uri | — | — |
| `nullable_note` | 可选备注 | string | 否 | 责任信息 | maxLength=100 | — | 可空字符串（type 数组）。 |

## 表单分组

- **基本信息**: `title`, `slug`, `priority`, `weight`, `status`, `schema_version`
- **联系信息**: `email`, `website`, `request_id`, `launch_date`, `created_at`, `daily_time`, `match_rule`, `ip_address`, `ipv6_address`, `host`, `contact`, `external_id`
- **内容设置**: `tags`, `attachments`, `notify`, `matrix`, `tree`, `badge`, `billing`, `scores`, `labels`
- **责任信息**: `owner`, `author`, `nullable_note`
- **attachments[] / General**: `filename`, `public`, `size`
- **tree / General**: `children`, `name`
- **billing / General**: `country`, `city`, `line_items`, `postal_code`
- **billing.line_items[] / General**: `qty`, `sku`
- **owner / General**: `email`, `mentor`, `name`
- **author / General**: `name`, `profile`
- **author / 偏好设置**: `prefs`
- **author.prefs / General**: `digest`, `timezone`

## 组合（oneOf/anyOf/allOf）

- `contact`: oneOf（2 分支）
- `external_id`: anyOf（2 分支）
- `badge`: allOf（2 部分）
- `billing`: allOf（2 部分）
- `owner.mentor`: anyOf（2 分支）

## 类型定义（$defs）

```json
{
  "Attachment": {
    "additionalProperties": false,
    "description": "发布附件。",
    "properties": {
      "filename": {
        "maxLength": 80,
        "minLength": 1,
        "pattern": "^[A-Za-z0-9._-]+$",
        "title": "文件名",
        "type": "string"
      },
      "public": {
        "default": false,
        "title": "公开",
        "type": "boolean"
      },
      "size": {
        "maximum": 1048576,
        "minimum": 0,
        "title": "字节数",
        "type": "integer"
      }
    },
    "required": [
      "filename"
    ],
    "title": "附件",
    "type": "object"
  },
  "Person": {
    "additionalProperties": false,
    "description": "负责人/审核人信息。",
    "properties": {
      "email": {
        "format": "email",
        "title": "邮箱",
        "type": "string"
      },
      "mentor": {
        "anyOf": [
          {
            "type": "null"
          },
          {
            "$ref": "#/$defs/Person"
          }
        ],
        "title": "导师"
      },
      "name": {
        "maxLength": 40,
        "minLength": 2,
        "title": "姓名",
        "type": "string"
      }
    },
    "required": [
      "name"
    ],
    "title": "人员",
    "type": "object"
  },
  "TreeNode": {
    "additionalProperties": false,
    "description": "递归分类树节点。",
    "properties": {
      "children": {
        "items": {
          "$ref": "#/$defs/TreeNode"
        },
        "maxItems": 5,
        "title": "子节点",
        "type": "array"
      },
      "name": {
        "maxLength": 40,
        "minLength": 1,
        "title": "节点名",
        "type": "string"
      }
    },
    "required": [
      "name"
    ],
    "title": "树节点",
    "type": "object"
  }
}
```

## 约束（机器可读）

```json
{
  "title": {
    "name": "title",
    "label": "标题",
    "type": "string",
    "required": true,
    "widget": "text",
    "section": "基本信息",
    "order": 0,
    "description": "发布计划标题，2..60 字符。",
    "options": [],
    "constraints": {
      "minLength": 2,
      "maxLength": 60
    }
  },
  "slug": {
    "name": "slug",
    "label": "短标识",
    "type": "string",
    "required": true,
    "widget": "text",
    "section": "基本信息",
    "order": 1,
    "description": "URL 短标识。",
    "options": [],
    "constraints": {
      "minLength": 3,
      "maxLength": 32,
      "pattern": "^[a-z][a-z0-9-]{2,31}$"
    }
  },
  "priority": {
    "name": "priority",
    "label": "优先级",
    "type": "integer",
    "required": true,
    "widget": "number",
    "section": "基本信息",
    "order": 2,
    "description": "1 最高，5 最低。",
    "options": [],
    "constraints": {
      "minimum": 1,
      "maximum": 5
    },
    "default": 3
  },
  "weight": {
    "name": "weight",
    "label": "权重",
    "type": "number",
    "required": false,
    "widget": "number",
    "section": "基本信息",
    "order": 3,
    "description": "0.5..99.5，步进 0.25。",
    "options": [],
    "constraints": {
      "minimum": 0.5,
      "maximum": 99.5,
      "exclusiveMinimum": 0.0,
      "exclusiveMaximum": 100.0,
      "multipleOf": 0.25
    },
    "default": 1.5
  },
  "status": {
    "name": "status",
    "label": "状态",
    "type": "string",
    "required": true,
    "widget": "select",
    "section": "基本信息",
    "order": 4,
    "description": "计划状态。",
    "options": [
      {
        "value": "draft",
        "label": "草稿"
      },
      {
        "value": "active",
        "label": "生效"
      },
      {
        "value": "archived",
        "label": "归档"
      }
    ],
    "constraints": {
      "enum": [
        "draft",
        "active",
        "archived"
      ]
    },
    "default": "draft"
  },
  "schema_version": {
    "name": "schema_version",
    "label": "版本标记",
    "type": "string",
    "required": false,
    "widget": "text",
    "section": "基本信息",
    "order": 5,
    "description": "常量版本标记。",
    "options": [],
    "constraints": {
      "const": "v2"
    }
  },
  "email": {
    "name": "email",
    "label": "联系邮箱",
    "type": "string",
    "required": true,
    "widget": "text",
    "section": "联系信息",
    "order": 6,
    "description": "发布联系邮箱（format=email）。",
    "options": [],
    "constraints": {
      "format": "email"
    }
  },
  "website": {
    "name": "website",
    "label": "官网 URL",
    "type": "string",
    "required": false,
    "widget": "text",
    "section": "联系信息",
    "order": 7,
    "description": "",
    "options": [],
    "constraints": {
      "format": "uri"
    }
  },
  "request_id": {
    "name": "request_id",
    "label": "请求编号",
    "type": "string",
    "required": false,
    "widget": "text",
    "section": "联系信息",
    "order": 8,
    "description": "",
    "options": [],
    "constraints": {
      "format": "uuid"
    }
  },
  "launch_date": {
    "name": "launch_date",
    "label": "发布日期",
    "type": "string",
    "required": false,
    "widget": "text",
    "section": "联系信息",
    "order": 9,
    "description": "",
    "options": [],
    "constraints": {
      "format": "date"
    }
  },
  "created_at": {
    "name": "created_at",
    "label": "创建时间",
    "type": "string",
    "required": false,
    "widget": "text",
    "section": "联系信息",
    "order": 10,
    "description": "",
    "options": [],
    "constraints": {
      "format": "date-time"
    }
  },
  "daily_time": {
    "name": "daily_time",
    "label": "每日提醒时间",
    "type": "string",
    "required": false,
    "widget": "text",
    "section": "联系信息",
    "order": 11,
    "description": "",
    "options": [],
    "constraints": {
      "format": "time"
    }
  },
  "match_rule": {
    "name": "match_rule",
    "label": "匹配规则",
    "type": "string",
    "required": false,
    "widget": "text",
    "section": "联系信息",
    "order": 12,
    "description": "",
    "options": [],
    "constraints": {
      "format": "regex"
    },
    "default": "^[a-z]+$"
  },
  "ip_address": {
    "name": "ip_address",
    "label": "IPv4 地址",
    "type": "string",
    "required": false,
    "widget": "text",
    "section": "联系信息",
    "order": 13,
    "description": "",
    "options": [],
    "constraints": {
      "format": "ipv4"
    }
  },
  "ipv6_address": {
    "name": "ipv6_address",
    "label": "IPv6 地址",
    "type": "string",
    "required": false,
    "widget": "text",
    "section": "联系信息",
    "order": 14,
    "description": "",
    "options": [],
    "constraints": {
      "format": "ipv6"
    }
  },
  "host": {
    "name": "host",
    "label": "主机名",
    "type": "string",
    "required": false,
    "widget": "text",
    "section": "联系信息",
    "order": 15,
    "description": "",
    "options": [],
    "constraints": {
      "format": "hostname"
    }
  },
  "tags": {
    "name": "tags",
    "label": "标签",
    "type": "array",
    "required": true,
    "widget": "array",
    "section": "内容设置",
    "order": 16,
    "description": "1..5 个唯一标签。",
    "options": [],
    "constraints": {
      "minItems": 1,
      "maxItems": 5,
      "uniqueItems": true
    },
    "default": [
      "release"
    ],
    "items": {
      "type": "string",
      "widget": "text",
      "constraints": {
        "minLength": 1,
        "maxLength": 16,
        "pattern": "^[a-z0-9-]+$"
      },
      "options": [],
      "description": ""
    }
  },
  "attachments": {
    "name": "attachments",
    "label": "附件",
    "type": "array",
    "required": false,
    "widget": "array",
    "section": "内容设置",
    "order": 17,
    "description": "最多 3 个附件对象。",
    "options": [],
    "constraints": {
      "maxItems": 3
    },
    "items": {
      "type": "object",
      "widget": "group",
      "constraints": {},
      "options": [],
      "description": "发布附件。",
      "fields": [
        {
          "name": "filename",
          "label": "文件名",
          "type": "string",
          "required": true,
          "widget": "text",
          "section": "General",
          "order": 0,
          "description": "",
          "options": [],
          "constraints": {
            "minLength": 1,
            "maxLength": 80,
            "pattern": "^[A-Za-z0-9._-]+$"
          }
        },
        {
          "name": "public",
          "label": "公开",
          "type": "boolean",
          "required": false,
          "widget": "checkbox",
          "section": "General",
          "order": 1,
          "description": "",
          "options": [],
          "constraints": {},
          "default": false
        },
        {
          "name": "size",
          "label": "字节数",
          "type": "integer",
          "required": false,
          "widget": "number",
          "section": "General",
          "order": 2,
          "description": "",
          "options": [],
          "constraints": {
            "minimum": 0,
            "maximum": 1048576
          }
        }
      ],
      "sections": [
        {
          "name": "General",
          "field_names": [
            "filename",
            "public",
            "size"
          ]
        }
      ],
      "additionalProperties": false,
      "ref": "#/$defs/Attachment"
    }
  },
  "notify": {
    "name": "notify",
    "label": "通知对象",
    "type": "array",
    "required": false,
    "widget": "array",
    "section": "内容设置",
    "order": 18,
    "description": "至少一个 @handle，最多 2 个。",
    "options": [],
    "constraints": {
      "minContains": 1,
      "maxContains": 2,
      "uniqueItems": true
    },
    "items": {
      "type": "string",
      "widget": "text",
      "constraints": {},
      "options": [],
      "description": ""
    },
    "contains": {
      "type": "string",
      "widget": "text",
      "constraints": {
        "pattern": "^@[a-z]+$"
      },
      "options": [],
      "description": ""
    }
  },
  "matrix": {
    "name": "matrix",
    "label": "二维矩阵",
    "type": "array",
    "required": false,
    "widget": "array",
    "section": "内容设置",
    "order": 19,
    "description": "1..3 行，每行 1..3 个 0..9 整数。",
    "options": [],
    "constraints": {
      "minItems": 1,
      "maxItems": 3
    },
    "items": {
      "type": "array",
      "widget": "array",
      "constraints": {
        "minItems": 1,
        "maxItems": 3
      },
      "options": [],
      "description": "",
      "items": {
        "type": "integer",
        "widget": "number",
        "constraints": {
          "minimum": 0,
          "maximum": 9
        },
        "options": [],
        "description": ""
      }
    }
  },
  "tree": {
    "name": "tree",
    "label": "分类树",
    "type": "object",
    "required": false,
    "widget": "group",
    "section": "内容设置",
    "order": 20,
    "description": "递归分类树（$ref TreeNode）。",
    "options": [],
    "constraints": {},
    "fields": [
      {
        "name": "children",
        "label": "子节点",
        "type": "array",
        "required": false,
        "widget": "array",
        "section": "General",
        "order": 0,
        "description": "",
        "options": [],
        "constraints": {
          "maxItems": 5
        },
        "items": {
          "type": "object",
          "widget": "group",
          "constraints": {},
          "options": [],
          "description": "递归分类树节点。",
          "ref": "#/$defs/TreeNode",
          "recursive": true
        }
      },
      {
        "name": "name",
        "label": "节点名",
        "type": "string",
        "required": true,
        "widget": "text",
        "section": "General",
        "order": 1,
        "description": "",
        "options": [],
        "constraints": {
          "minLength": 1,
          "maxLength": 40
        }
      }
    ],
    "sections": [
      {
        "name": "General",
        "field_names": [
          "children",
          "name"
        ]
      }
    ],
    "ref": "#/$defs/TreeNode",
    "additionalProperties": false
  },
  "contact": {
    "name": "contact",
    "label": "联系方式",
    "type": "oneOf",
    "required": false,
    "widget": "group",
    "section": "联系信息",
    "order": 21,
    "description": "邮箱或电话二选一（oneOf 对象分支）。",
    "options": [],
    "constraints": {},
    "variants": [
      {
        "type": "object",
        "widget": "group",
        "constraints": {},
        "options": [],
        "description": "",
        "fields": [
          {
            "name": "kind",
            "label": "类型",
            "type": "string",
            "required": true,
            "widget": "text",
            "section": "General",
            "order": 0,
            "description": "",
            "options": [],
            "constraints": {
              "const": "email"
            }
          },
          {
            "name": "value",
            "label": "邮箱",
            "type": "string",
            "required": true,
            "widget": "text",
            "section": "General",
            "order": 1,
            "description": "",
            "options": [],
            "constraints": {
              "format": "email"
            }
          }
        ],
        "sections": [
          {
            "name": "General",
            "field_names": [
              "kind",
              "value"
            ]
          }
        ],
        "additionalProperties": false
      },
      {
        "type": "object",
        "widget": "group",
        "constraints": {},
        "options": [],
        "description": "",
        "fields": [
          {
            "name": "kind",
            "label": "类型",
            "type": "string",
            "required": true,
            "widget": "text",
            "section": "General",
            "order": 0,
            "description": "",
            "options": [],
            "constraints": {
              "const": "phone"
            }
          },
          {
            "name": "value",
            "label": "电话",
            "type": "string",
            "required": true,
            "widget": "text",
            "section": "General",
            "order": 1,
            "description": "",
            "options": [],
            "constraints": {
              "pattern": "^[0-9+ -]{6,20}$"
            }
          }
        ],
        "sections": [
          {
            "name": "General",
            "field_names": [
              "kind",
              "value"
            ]
          }
        ],
        "additionalProperties": false
      }
    ]
  },
  "external_id": {
    "name": "external_id",
    "label": "外部编号",
    "type": "anyOf",
    "required": false,
    "widget": "group",
    "section": "联系信息",
    "order": 22,
    "description": "UUID 或正整数（anyOf）。",
    "options": [],
    "constraints": {},
    "variants": [
      {
        "type": "string",
        "widget": "text",
        "constraints": {
          "format": "uuid"
        },
        "options": [],
        "description": ""
      },
      {
        "type": "integer",
        "widget": "number",
        "constraints": {
          "minimum": 1
        },
        "options": [],
        "description": ""
      }
    ]
  },
  "badge": {
    "name": "badge",
    "label": "徽章",
    "type": "string",
    "required": false,
    "widget": "text",
    "section": "内容设置",
    "order": 23,
    "description": "allOf 标量约束：至少 4 字符且形如 ABC-12。",
    "options": [],
    "constraints": {
      "minLength": 4,
      "pattern": "^[A-Z]{3}-[0-9]{2}$"
    },
    "allOf": [
      {
        "type": "string",
        "widget": "text",
        "constraints": {
          "minLength": 4
        },
        "options": [],
        "description": ""
      },
      {
        "type": "string",
        "widget": "text",
        "constraints": {
          "pattern": "^[A-Z]{3}-[0-9]{2}$"
        },
        "options": [],
        "description": ""
      }
    ]
  },
  "billing": {
    "name": "billing",
    "label": "账单信息",
    "type": "object",
    "required": false,
    "widget": "group",
    "section": "内容设置",
    "order": 24,
    "description": "allOf 合并对象（country + city/postal_code/line_items）。",
    "options": [],
    "constraints": {},
    "fields": [
      {
        "name": "country",
        "label": "国家代码",
        "type": "string",
        "required": true,
        "widget": "text",
        "section": "General",
        "order": 0,
        "description": "",
        "options": [],
        "constraints": {
          "minLength": 2,
          "maxLength": 40
        }
      },
      {
        "name": "city",
        "label": "城市",
        "type": "string",
        "required": true,
        "widget": "text",
        "section": "General",
        "order": 1,
        "description": "",
        "options": [],
        "constraints": {
          "minLength": 1,
          "maxLength": 40
        }
      },
      {
        "name": "line_items",
        "label": "行项目",
        "type": "array",
        "required": false,
        "widget": "array",
        "section": "General",
        "order": 2,
        "description": "",
        "options": [],
        "constraints": {
          "minItems": 1
        },
        "items": {
          "type": "object",
          "widget": "group",
          "constraints": {},
          "options": [],
          "description": "",
          "fields": [
            {
              "name": "qty",
              "label": "qty",
              "type": "integer",
              "required": true,
              "widget": "number",
              "section": "General",
              "order": 0,
              "description": "",
              "options": [],
              "constraints": {
                "minimum": 1
              }
            },
            {
              "name": "sku",
              "label": "sku",
              "type": "string",
              "required": true,
              "widget": "text",
              "section": "General",
              "order": 1,
              "description": "",
              "options": [],
              "constraints": {
                "minLength": 1,
                "maxLength": 20
              }
            }
          ],
          "sections": [
            {
              "name": "General",
              "field_names": [
                "qty",
                "sku"
              ]
            }
          ],
          "additionalProperties": false
        }
      },
      {
        "name": "postal_code",
        "label": "邮编",
        "type": "string",
        "required": false,
        "widget": "text",
        "section": "General",
        "order": 3,
        "description": "",
        "options": [],
        "constraints": {
          "pattern": "^[0-9A-Za-z-]{3,10}$"
        }
      }
    ],
    "sections": [
      {
        "name": "General",
        "field_names": [
          "country",
          "city",
          "line_items",
          "postal_code"
        ]
      }
    ],
    "allOf": [
      {
        "type": "object",
        "widget": "group",
        "constraints": {},
        "options": [],
        "description": "",
        "fields": [
          {
            "name": "country",
            "label": "国家代码",
            "type": "string",
            "required": true,
            "widget": "text",
            "section": "General",
            "order": 0,
            "description": "",
            "options": [],
            "constraints": {
              "minLength": 2,
              "maxLength": 40
            }
          }
        ],
        "sections": [
          {
            "name": "General",
            "field_names": [
              "country"
            ]
          }
        ]
      },
      {
        "type": "object",
        "widget": "group",
        "constraints": {},
        "options": [],
        "description": "",
        "fields": [
          {
            "name": "city",
            "label": "城市",
            "type": "string",
            "required": true,
            "widget": "text",
            "section": "General",
            "order": 0,
            "description": "",
            "options": [],
            "constraints": {
              "minLength": 1,
              "maxLength": 40
            }
          },
          {
            "name": "line_items",
            "label": "行项目",
            "type": "array",
            "required": false,
            "widget": "array",
            "section": "General",
            "order": 1,
            "description": "",
            "options": [],
            "constraints": {
              "minItems": 1
            },
            "items": {
              "type": "object",
              "widget": "group",
              "constraints": {},
              "options": [],
              "description": "",
              "fields": [
                {
                  "name": "qty",
                  "label": "qty",
                  "type": "integer",
                  "required": true,
                  "widget": "number",
                  "section": "General",
                  "order": 0,
                  "description": "",
                  "options": [],
                  "constraints": {
                    "minimum": 1
                  }
                },
                {
                  "name": "sku",
                  "label": "sku",
                  "type": "string",
                  "required": true,
                  "widget": "text",
                  "section": "General",
                  "order": 1,
                  "description": "",
                  "options": [],
                  "constraints": {
                    "minLength": 1,
                    "maxLength": 20
                  }
                }
              ],
              "sections": [
                {
                  "name": "General",
                  "field_names": [
                    "qty",
                    "sku"
                  ]
                }
              ],
              "additionalProperties": false
            }
          },
          {
            "name": "postal_code",
            "label": "邮编",
            "type": "string",
            "required": false,
            "widget": "text",
            "section": "General",
            "order": 2,
            "description": "",
            "options": [],
            "constraints": {
              "pattern": "^[0-9A-Za-z-]{3,10}$"
            }
          }
        ],
        "sections": [
          {
            "name": "General",
            "field_names": [
              "city",
              "line_items",
              "postal_code"
            ]
          }
        ]
      }
    ]
  },
  "scores": {
    "name": "scores",
    "label": "评分表",
    "type": "object",
    "required": false,
    "widget": "group",
    "section": "内容设置",
    "order": 25,
    "description": "动态键（propertyNames）与 additionalProperties schema。",
    "options": [],
    "constraints": {
      "minProperties": 1,
      "maxProperties": 10
    },
    "fields": [],
    "sections": [],
    "additionalPropertiesSchema": {
      "type": "integer",
      "widget": "number",
      "constraints": {
        "minimum": 0,
        "maximum": 100
      },
      "options": [],
      "description": ""
    },
    "propertyNames": {
      "type": "string",
      "widget": "text",
      "constraints": {
        "pattern": "^[a-z][a-z0-9_]{0,15}$"
      },
      "options": [],
      "description": ""
    }
  },
  "labels": {
    "name": "labels",
    "label": "标签映射",
    "type": "object",
    "required": false,
    "widget": "group",
    "section": "内容设置",
    "order": 26,
    "description": "patternProperties + additionalProperties=false。",
    "options": [],
    "constraints": {},
    "fields": [],
    "sections": [],
    "additionalProperties": false,
    "patternProperties": [
      {
        "pattern": "^[a-z_]+$",
        "schema": {
          "type": "string",
          "widget": "text",
          "constraints": {
            "minLength": 1,
            "maxLength": 30
          },
          "options": [],
          "description": ""
        }
      }
    ]
  },
  "owner": {
    "name": "owner",
    "label": "负责人",
    "type": "object",
    "required": false,
    "widget": "group",
    "section": "责任信息",
    "order": 27,
    "description": "计划负责人（$ref Person）。",
    "options": [],
    "constraints": {},
    "fields": [
      {
        "name": "email",
        "label": "邮箱",
        "type": "string",
        "required": false,
        "widget": "text",
        "section": "General",
        "order": 0,
        "description": "",
        "options": [],
        "constraints": {
          "format": "email"
        }
      },
      {
        "name": "mentor",
        "label": "导师",
        "type": "anyOf",
        "required": false,
        "widget": "group",
        "section": "General",
        "order": 1,
        "description": "负责人/审核人信息。",
        "options": [],
        "constraints": {},
        "variants": [
          {
            "type": "null",
            "widget": "hidden",
            "constraints": {},
            "options": [],
            "description": ""
          },
          {
            "type": "object",
            "widget": "group",
            "constraints": {},
            "options": [],
            "description": "负责人/审核人信息。",
            "ref": "#/$defs/Person",
            "recursive": true
          }
        ]
      },
      {
        "name": "name",
        "label": "姓名",
        "type": "string",
        "required": true,
        "widget": "text",
        "section": "General",
        "order": 2,
        "description": "",
        "options": [],
        "constraints": {
          "minLength": 2,
          "maxLength": 40
        }
      }
    ],
    "sections": [
      {
        "name": "General",
        "field_names": [
          "email",
          "mentor",
          "name"
        ]
      }
    ],
    "ref": "#/$defs/Person",
    "additionalProperties": false
  },
  "author": {
    "name": "author",
    "label": "作者信息",
    "type": "object",
    "required": false,
    "widget": "group",
    "section": "责任信息",
    "order": 28,
    "description": "嵌套对象（含更深一层 prefs）。",
    "options": [],
    "constraints": {},
    "fields": [
      {
        "name": "name",
        "label": "姓名",
        "type": "string",
        "required": true,
        "widget": "text",
        "section": "General",
        "order": 0,
        "description": "",
        "options": [],
        "constraints": {
          "minLength": 1,
          "maxLength": 40
        }
      },
      {
        "name": "prefs",
        "label": "偏好",
        "type": "object",
        "required": false,
        "widget": "group",
        "section": "偏好设置",
        "order": 1,
        "description": "",
        "options": [],
        "constraints": {},
        "fields": [
          {
            "name": "digest",
            "label": "摘要模式",
            "type": "boolean",
            "required": false,
            "widget": "checkbox",
            "section": "General",
            "order": 0,
            "description": "",
            "options": [],
            "constraints": {},
            "default": true
          },
          {
            "name": "timezone",
            "label": "时区",
            "type": "string",
            "required": false,
            "widget": "select",
            "section": "General",
            "order": 1,
            "description": "",
            "options": [
              {
                "value": "UTC",
                "label": "UTC"
              },
              {
                "value": "Asia/Shanghai",
                "label": "Asia/Shanghai"
              }
            ],
            "constraints": {
              "enum": [
                "UTC",
                "Asia/Shanghai"
              ]
            },
            "default": "UTC"
          }
        ],
        "sections": [
          {
            "name": "General",
            "field_names": [
              "digest",
              "timezone"
            ]
          }
        ],
        "additionalProperties": false
      },
      {
        "name": "profile",
        "label": "主页",
        "type": "string",
        "required": false,
        "widget": "text",
        "section": "General",
        "order": 2,
        "description": "",
        "options": [],
        "constraints": {
          "format": "uri"
        }
      }
    ],
    "sections": [
      {
        "name": "General",
        "field_names": [
          "name",
          "profile"
        ]
      },
      {
        "name": "偏好设置",
        "field_names": [
          "prefs"
        ]
      }
    ],
    "additionalProperties": false
  },
  "nullable_note": {
    "name": "nullable_note",
    "label": "可选备注",
    "type": "string",
    "required": false,
    "widget": "text",
    "section": "责任信息",
    "order": 29,
    "description": "可空字符串（type 数组）。",
    "options": [],
    "constraints": {
      "maxLength": 100
    },
    "nullable": true
  }
}
```

## 示例

### 示例 1

```json
{
  "attachments": [
    {
      "filename": "notes.txt",
      "public": true,
      "size": 1200
    }
  ],
  "author": {
    "name": "Bob",
    "prefs": {
      "digest": false,
      "timezone": "Asia/Shanghai"
    },
    "profile": "https://example.com/bob"
  },
  "badge": "REL-20",
  "billing": {
    "city": "Beijing",
    "country": "CN",
    "line_items": [
      {
        "qty": 2,
        "sku": "A-1"
      }
    ],
    "postal_code": "100000"
  },
  "contact": {
    "kind": "email",
    "value": "contact@example.com"
  },
  "created_at": "2026-12-20T10:30:00+08:00",
  "daily_time": "09:00:00+08:00",
  "email": "release@example.com",
  "external_id": "123e4567-e89b-12d3-a456-426614174001",
  "host": "release.example.com",
  "ip_address": "192.168.1.10",
  "ipv6_address": "2001:db8::1",
  "labels": {
    "area": "platform"
  },
  "launch_date": "2026-12-20",
  "match_rule": "^[a-z]+$",
  "matrix": [
    [
      1,
      2
    ],
    [
      3,
      4
    ]
  ],
  "notify": [
    "@alice",
    "bob"
  ],
  "nullable_note": null,
  "owner": {
    "email": "alice@example.com",
    "mentor": null,
    "name": "Alice"
  },
  "priority": 2,
  "request_id": "123e4567-e89b-12d3-a456-426614174000",
  "schema_version": "v2",
  "scores": {
    "quality": 95,
    "speed": 80
  },
  "slug": "xingqiao-2-0",
  "status": "active",
  "tags": [
    "release",
    "web"
  ],
  "title": "星桥 2.0 发布计划",
  "tree": {
    "children": [
      {
        "children": [],
        "name": "child"
      }
    ],
    "name": "root"
  },
  "website": "https://example.com/releases/2.0",
  "weight": 3.75
}
```

### 示例 2

```json
{
  "badge": "ABC-12",
  "billing": {
    "city": "NYC",
    "country": "US"
  },
  "contact": {
    "kind": "phone",
    "value": "+86 10 12345678"
  },
  "email": "min@example.com",
  "external_id": 42,
  "labels": {
    "x": "y"
  },
  "matrix": [
    [
      0
    ]
  ],
  "notify": [
    "@team"
  ],
  "priority": 5,
  "schema_version": "v2",
  "scores": {
    "a": 1
  },
  "slug": "min-plan",
  "status": "draft",
  "tags": [
    "min"
  ],
  "title": "最小发布计划",
  "tree": {
    "name": "root"
  },
  "weight": 1.5
}
```
