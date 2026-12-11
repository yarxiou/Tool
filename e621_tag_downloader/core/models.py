"""数据模型。"""
from dataclasses import dataclass
from urllib.parse import urlparse
import os


@dataclass
class Tag:
    name: str
    count: int = 0
    category: int = 0

    def __str__(self) -> str:
        return self.name


@dataclass
class Post:
    id: int
    file_url: str
    preview_url: str = ""
    tags: str = ""
    rating: str = ""

    @property
    def filename(self) -> str:
        base = os.path.basename(urlparse(self.file_url).path)
        return f"{self.id}_{base}"
