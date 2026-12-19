# GENERATED from digest 32ec8969d495a8191f5861c4756bc07119075fb4dd0ce10fc0bc14b1894ded69 DO NOT EDIT
"""Generated TypedDict for nf-generated:release-note. DO NOT EDIT."""

from typing import Literal, NotRequired, Required, TypedDict

SCHEMA_ID = 'nf-generated:release-note'
SCHEMA_VERSION = '1.0.0'
SOURCE_DIGEST = '32ec8969d495a8191f5861c4756bc07119075fb4dd0ce10fc0bc14b1894ded69'
REQUIRED_FIELDS = ('title', 'slug', 'status')
OPTIONAL_FIELDS = ('priority', 'summary', 'pinned')
FIELD_ORDER = ('title', 'slug', 'status', 'priority', 'summary', 'pinned')


class ReleaseNote(TypedDict, total=False):
    title: Required[str]
    slug: Required[str]
    status: Required[Literal['draft', 'review', 'final']]
    priority: NotRequired[int]
    summary: NotRequired[str]
    pinned: NotRequired[bool]


__all__ = ['ReleaseNote', 'SCHEMA_ID', 'SCHEMA_VERSION', 'SOURCE_DIGEST', 'REQUIRED_FIELDS', 'OPTIONAL_FIELDS', 'FIELD_ORDER']
