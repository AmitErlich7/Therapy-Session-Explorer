"""SeaweedFS access through its S3 API."""
import os
import time

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError


class Storage:
    def __init__(self, endpoint: str, bucket: str, public_endpoint: str | None = None):
        """`public_endpoint` is the host users reach (used for presigned links)."""
        self.bucket = bucket
        cfg = Config(s3={"addressing_style": "path"}, signature_version="s3v4")
        creds = {
            "aws_access_key_id": os.getenv("S3_ACCESS_KEY", "any"),
            "aws_secret_access_key": os.getenv("S3_SECRET_KEY", "any"),
            "region_name": "us-east-1",
            "config": cfg,
        }
        self._s3 = boto3.client("s3", endpoint_url=endpoint, **creds)
        self._public = boto3.client("s3", endpoint_url=public_endpoint or endpoint, **creds)

    def ensure_bucket(self, retries: int = 30, delay: float = 2.0) -> None:
        """Create the bucket if missing, waiting while the storage service is still starting."""
        for attempt in range(1, retries + 1):
            try:
                try:
                    self._s3.head_bucket(Bucket=self.bucket)
                except ClientError:
                    self._s3.create_bucket(Bucket=self.bucket)
                return
            except (BotoCoreError, ClientError):
                if attempt == retries:
                    raise
                time.sleep(delay)

    def put(self, key: str, data: bytes) -> None:
        self._s3.put_object(Bucket=self.bucket, Key=key, Body=data)

    def get(self, key: str) -> bytes:
        return self._s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def exists(self, key: str) -> bool:
        try:
            self._s3.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError:
            return False

    def presign(self, key: str, seconds: int) -> str:
        """Time-limited download link. Treat the result as secret: never log it."""
        return self._public.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=seconds
        )
