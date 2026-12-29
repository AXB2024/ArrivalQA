"""Offset pagination shared by every list endpoint: ?page=1&page_size=25 (max 100)."""

from dataclasses import dataclass
from typing import Generic, TypeVar

from fastapi import Query
from pydantic import BaseModel

MAX_PAGE_SIZE = 100

ItemT = TypeVar("ItemT")


@dataclass(frozen=True)
class PageParams:
    page: int
    page_size: int

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


def page_params(
    page: int = Query(1, ge=1, description="1-based page number"),
    page_size: int = Query(25, ge=1, le=MAX_PAGE_SIZE, description="Items per page"),
) -> PageParams:
    return PageParams(page=page, page_size=page_size)


class Page(BaseModel, Generic[ItemT]):  # noqa: UP046  (pydantic generics need Generic[])
    items: list[ItemT]
    page: int
    page_size: int
    total: int
