"""Read and write files in S3."""
import json

from botocore.exceptions import ClientError

from services.aws import client


def upload_bytes(bucket: str, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
    client("s3").put_object(Bucket=bucket, Key=key, Body=data, ContentType=content_type)
    return f"s3://{bucket}/{key}"


def upload_text(bucket: str, key: str, text: str) -> str:
    return upload_bytes(bucket, key, text.encode("utf-8"), "text/plain; charset=utf-8")


def get_bytes(bucket: str, key: str) -> bytes:
    return client("s3").get_object(Bucket=bucket, Key=key)["Body"].read()


def get_text(bucket: str, key: str) -> str:
    return get_bytes(bucket, key).decode("utf-8")


def split_uri(uri: str) -> tuple[str, str]:
    """'s3://bucket/a/b.txt' -> ('bucket', 'a/b.txt')"""
    bucket, key = uri.removeprefix("s3://").split("/", 1)
    return bucket, key


def put_json(bucket: str, key: str, data: dict) -> str:
    return upload_bytes(bucket, key, json.dumps(data, indent=2).encode("utf-8"), "application/json")


def get_json(bucket: str, key: str) -> dict | None:
    """Returns None if the object doesn't exist."""
    try:
        body = client("s3").get_object(Bucket=bucket, Key=key)["Body"].read()
    except ClientError as e:
        if e.response["Error"]["Code"] in ("NoSuchKey", "404"):
            return None
        raise
    return json.loads(body)


def exists(bucket: str, key: str) -> bool:
    try:
        client("s3").head_object(Bucket=bucket, Key=key)
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
            return False
        raise


def list_keys(bucket: str, prefix: str, start_after: str | None = None) -> list[str]:
    """Keys under prefix, in sorted order. start_after skips keys up to and including that key."""
    keys, token = [], None
    while True:
        kw = {"Bucket": bucket, "Prefix": prefix}
        if start_after:
            kw["StartAfter"] = start_after
        if token:
            kw["ContinuationToken"] = token
        resp = client("s3").list_objects_v2(**kw)
        keys += [o["Key"] for o in resp.get("Contents", [])]
        if not resp.get("IsTruncated"):
            return keys
        token = resp["NextContinuationToken"]


def delete_keys(bucket: str, keys: list[str]) -> None:
    for i in range(0, len(keys), 1000):
        chunk = [{"Key": k} for k in keys[i:i + 1000]]
        if chunk:
            client("s3").delete_objects(Bucket=bucket, Delete={"Objects": chunk})
