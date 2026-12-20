# GENERATED from digest 9d1c8fa19486ad9ec34fed07941fecc536fdb466567f7d8f44fd75b988249980 DO NOT EDIT
"""Generated TypedDict for nf-generated:release-plan. DO NOT EDIT."""

from typing import Any, Literal, NotRequired, Required, TypedDict, Union

SCHEMA_ID = 'nf-generated:release-plan'
SCHEMA_VERSION = '2.0.0'
SOURCE_DIGEST = '9d1c8fa19486ad9ec34fed07941fecc536fdb466567f7d8f44fd75b988249980'
DIALECT = 'full'
REQUIRED_FIELDS = ('title', 'slug', 'priority', 'status', 'email', 'tags')
OPTIONAL_FIELDS = ('weight', 'schema_version', 'website', 'request_id', 'launch_date', 'created_at', 'daily_time', 'match_rule', 'ip_address', 'ipv6_address', 'host', 'attachments', 'notify', 'matrix', 'tree', 'contact', 'external_id', 'badge', 'billing', 'scores', 'labels', 'owner', 'author', 'nullable_note')
FIELD_ORDER = ('title', 'slug', 'priority', 'weight', 'status', 'schema_version', 'email', 'website', 'request_id', 'launch_date', 'created_at', 'daily_time', 'match_rule', 'ip_address', 'ipv6_address', 'host', 'tags', 'attachments', 'notify', 'matrix', 'tree', 'contact', 'external_id', 'badge', 'billing', 'scores', 'labels', 'owner', 'author', 'nullable_note')
CLASS_NAMES = ('Attachment', 'Person', 'ReleasePlan', 'ReleasePlanAuthor', 'ReleasePlanAuthorPrefs', 'ReleasePlanBilling', 'ReleasePlanBillingLineItemsItem', 'ReleasePlanContactVariant0', 'ReleasePlanContactVariant1', 'TreeNode')


class Attachment(TypedDict, total=False):
    filename: Required[str]
    public: NotRequired[bool]
    size: NotRequired[int]

class Person(TypedDict, total=False):
    email: NotRequired[str]
    mentor: NotRequired[Union[None, "Person"]]
    name: Required[str]

class ReleasePlan(TypedDict, total=False):
    title: Required[str]
    slug: Required[str]
    priority: Required[int]
    weight: NotRequired[float]
    status: Required[Literal['draft', 'active', 'archived']]
    schema_version: NotRequired[Literal['v2']]
    email: Required[str]
    website: NotRequired[str]
    request_id: NotRequired[str]
    launch_date: NotRequired[str]
    created_at: NotRequired[str]
    daily_time: NotRequired[str]
    match_rule: NotRequired[str]
    ip_address: NotRequired[str]
    ipv6_address: NotRequired[str]
    host: NotRequired[str]
    tags: Required[list[str]]
    attachments: NotRequired[list["Attachment"]]
    notify: NotRequired[list[str]]
    matrix: NotRequired[list[list[int]]]
    tree: NotRequired["TreeNode"]
    contact: NotRequired[Union["ReleasePlanContactVariant0", "ReleasePlanContactVariant1"]]
    external_id: NotRequired[Union[str, int]]
    badge: NotRequired[str]
    billing: NotRequired["ReleasePlanBilling"]
    scores: NotRequired[dict[str, int]]
    labels: NotRequired[dict[str, str]]
    owner: NotRequired["Person"]
    author: NotRequired["ReleasePlanAuthor"]
    nullable_note: NotRequired[Union[str, None]]

class ReleasePlanAuthor(TypedDict, total=False):
    name: Required[str]
    prefs: NotRequired["ReleasePlanAuthorPrefs"]
    profile: NotRequired[str]

class ReleasePlanAuthorPrefs(TypedDict, total=False):
    digest: NotRequired[bool]
    timezone: NotRequired[Literal['UTC', 'Asia/Shanghai']]

class ReleasePlanBilling(TypedDict, total=False):
    country: Required[str]
    city: Required[str]
    line_items: NotRequired[list["ReleasePlanBillingLineItemsItem"]]
    postal_code: NotRequired[str]

class ReleasePlanBillingLineItemsItem(TypedDict, total=False):
    qty: Required[int]
    sku: Required[str]

class ReleasePlanContactVariant0(TypedDict, total=False):
    kind: Required[Literal['email']]
    value: Required[str]

class ReleasePlanContactVariant1(TypedDict, total=False):
    kind: Required[Literal['phone']]
    value: Required[str]

class TreeNode(TypedDict, total=False):
    children: NotRequired[list["TreeNode"]]
    name: Required[str]

__all__ = ['Attachment', 'Person', 'ReleasePlan', 'ReleasePlanAuthor', 'ReleasePlanAuthorPrefs', 'ReleasePlanBilling', 'ReleasePlanBillingLineItemsItem', 'ReleasePlanContactVariant0', 'ReleasePlanContactVariant1', 'TreeNode', 'SCHEMA_ID', 'SCHEMA_VERSION', 'SOURCE_DIGEST', 'DIALECT', 'REQUIRED_FIELDS', 'OPTIONAL_FIELDS', 'FIELD_ORDER', 'CLASS_NAMES']
