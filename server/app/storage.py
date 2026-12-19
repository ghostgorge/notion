"""文件存储抽象：本地目录（单机/测试）或 S3 兼容对象存储（MinIO，生产推荐）。"""

import os
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path
from typing import BinaryIO, Protocol

from starlette.concurrency import run_in_threadpool

from .config import get_settings

CHUNK = 1024 * 256


class Storage(Protocol):
    async def put(self, key: str, data: BinaryIO, size: int, content_type: str) -> None: ...
    def open(self, key: str) -> Iterator[bytes]: ...
    async def exists(self, key: str) -> bool: ...
    async def delete(self, key: str) -> None: ...
    async def ping(self) -> None: ...


class LocalStorage:
    def __init__(self, root: str):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if self.root not in path.parents:
            raise ValueError("非法的存储路径")
        return path

    async def put(self, key: str, data: BinaryIO, size: int, content_type: str) -> None:
        def _write() -> None:
            path = self._path(key)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".part")
            with open(tmp, "wb") as out:
                while chunk := data.read(CHUNK):
                    out.write(chunk)
            os.replace(tmp, path)

        await run_in_threadpool(_write)

    def open(self, key: str) -> Iterator[bytes]:
        with open(self._path(key), "rb") as f:
            while chunk := f.read(CHUNK):
                yield chunk

    async def exists(self, key: str) -> bool:
        return await run_in_threadpool(lambda: self._path(key).is_file())

    async def delete(self, key: str) -> None:
        await run_in_threadpool(lambda: self._path(key).unlink(missing_ok=True))

    async def ping(self) -> None:
        if not self.root.is_dir():
            raise RuntimeError("存储目录不可用")


class S3Storage:
    def __init__(self, endpoint: str, access_key: str, secret_key: str, bucket: str, secure: bool):
        from minio import Minio

        self.client = Minio(endpoint, access_key=access_key, secret_key=secret_key, secure=secure)
        self.bucket = bucket
        self._bucket_ready = False

    def _ensure_bucket(self) -> None:
        if not self._bucket_ready:
            if not self.client.bucket_exists(self.bucket):
                self.client.make_bucket(self.bucket)
            self._bucket_ready = True

    async def put(self, key: str, data: BinaryIO, size: int, content_type: str) -> None:
        def _put() -> None:
            self._ensure_bucket()
            self.client.put_object(self.bucket, key, data, size, content_type=content_type)

        await run_in_threadpool(_put)

    def open(self, key: str) -> Iterator[bytes]:
        resp = self.client.get_object(self.bucket, key)
        try:
            yield from resp.stream(CHUNK)
        finally:
            resp.close()
            resp.release_conn()

    async def exists(self, key: str) -> bool:
        from minio.error import S3Error

        def _stat() -> bool:
            try:
                self.client.stat_object(self.bucket, key)
                return True
            except S3Error as exc:
                if exc.code in ("NoSuchKey", "NoSuchObject", "NoSuchBucket"):
                    return False
                raise

        return await run_in_threadpool(_stat)

    async def delete(self, key: str) -> None:
        await run_in_threadpool(self.client.remove_object, self.bucket, key)

    async def ping(self) -> None:
        await run_in_threadpool(self._ensure_bucket)


@lru_cache
def get_storage() -> Storage:
    s = get_settings()
    if s.storage_driver == "s3":
        return S3Storage(s.s3_endpoint, s.s3_access_key, s.s3_secret_key, s.s3_bucket, s.s3_secure)
    return LocalStorage(s.storage_local_dir)
