"""Skema Pydantic untuk semua response API."""

from typing import List, Optional

from pydantic import BaseModel, Field


class SearchResultItem(BaseModel):
    """Satu hasil pencarian manga/manhwa."""

    title: str
    slug: str
    url: str
    thumbnail: Optional[str] = None


class SearchResponse(BaseModel):
    query: str
    count: int = 0
    results: List[SearchResultItem] = Field(default_factory=list)


class Chapter(BaseModel):
    """Satu entri chapter di halaman detail manga."""

    title: str
    slug: str
    url: str
    date: Optional[str] = None


class ComicDetail(BaseModel):
    """Detail lengkap satu manga/manhwa."""

    title: str
    slug: str
    url: str
    thumbnail: Optional[str] = None
    synopsis: Optional[str] = None
    genres: List[str] = Field(default_factory=list)
    type: Optional[str] = None            # Manga / Manhwa / Manhua / Novel
    status: Optional[str] = None          # Ongoing / Completed
    rating: Optional[str] = None
    alternative_titles: List[str] = Field(default_factory=list)
    released: Optional[str] = None
    author: Optional[str] = None
    artist: Optional[str] = None
    chapters: List[Chapter] = Field(default_factory=list)
    total_chapters: int = 0


class ChapterResponse(BaseModel):
    """Response endpoint baca chapter: daftar URL gambar halaman komik."""

    title: Optional[str] = None
    slug: str
    url: str
    images: List[str] = Field(default_factory=list)
    prev_chapter_url: Optional[str] = None
    next_chapter_url: Optional[str] = None


class LatestItem(BaseModel):
    """Satu item pada daftar update terbaru."""

    title: str
    slug: str
    url: str
    thumbnail: Optional[str] = None
    type: Optional[str] = None
    latest_chapter: Optional[Chapter] = None


class LatestResponse(BaseModel):
    type: Optional[str] = None
    page: int = 1
    count: int = 0
    results: List[LatestItem] = Field(default_factory=list)
