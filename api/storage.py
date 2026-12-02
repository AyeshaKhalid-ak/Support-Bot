import os
import boto3
from botocore.exceptions import ClientError

def get_s3_client():
    endpoint = os.getenv("MINIO_ENDPOINT", "minio:9000")
    user = os.getenv("MINIO_ROOT_USER")
    password = os.getenv("MINIO_ROOT_PASSWORD")
    if not user or not password:
        raise RuntimeError("MINIO_ROOT_USER and MINIO_ROOT_PASSWORD environment variables are required")

    return boto3.client(
        "s3",
        endpoint_url=f"http://{endpoint}",
        aws_access_key_id=user,
        aws_secret_access_key=password,
        region_name="us-east-1",
    )

BUCKET_NAME = "asaar-guides"


def _tenant_key(tenant_id: str, filename: str) -> str:
    """Prefix all MinIO object keys with the tenant_id to enforce isolation."""
    # Sanitize: strip any leading slashes from filename to avoid double-slash
    clean = filename.lstrip("/")
    return f"{tenant_id}/{clean}"


def list_guides(tenant_id: str) -> list:
    s3 = get_s3_client()
    prefix = f"{tenant_id}/"
    try:
        response = s3.list_objects_v2(Bucket=BUCKET_NAME, Prefix=prefix)
        files = []
        for obj in response.get("Contents", []):
            key = obj["Key"]
            # Skip folder markers
            if key.endswith("/"):
                continue
            # Strip the tenant prefix so callers see bare filenames
            bare_name = key[len(prefix):]
            files.append({
                "filename": bare_name,
                "size": obj["Size"],
                "last_modified": obj["LastModified"].isoformat(),
            })
        return files
    except ClientError as e:
        print(f"Error listing guides for tenant {tenant_id}: {e}")
        return []


def upload_guide(tenant_id: str, filename: str, file_bytes: bytes) -> bool:
    s3 = get_s3_client()
    key = _tenant_key(tenant_id, filename)
    try:
        s3.put_object(Bucket=BUCKET_NAME, Key=key, Body=file_bytes)
        return True
    except ClientError as e:
        print(f"Error uploading guide {filename} for tenant {tenant_id}: {e}")
        return False


def get_guide_content(tenant_id: str, filename: str) -> str | None:
    """Returns decoded text for plain-text files, or None on failure."""
    s3 = get_s3_client()
    key = _tenant_key(tenant_id, filename)
    try:
        response = s3.get_object(Bucket=BUCKET_NAME, Key=key)
        return response["Body"].read().decode("utf-8", errors="replace")
    except ClientError as e:
        print(f"Error getting guide content {filename} for tenant {tenant_id}: {e}")
        return None


def get_guide_raw_bytes(tenant_id: str, filename: str) -> bytes | None:
    """Returns the raw bytes of a guide file (needed for binary formats like docx)."""
    s3 = get_s3_client()
    key = _tenant_key(tenant_id, filename)
    try:
        response = s3.get_object(Bucket=BUCKET_NAME, Key=key)
        return response["Body"].read()
    except ClientError as e:
        print(f"Error getting guide bytes {filename} for tenant {tenant_id}: {e}")
        return None


def delete_guide(tenant_id: str, filename: str) -> bool:
    s3 = get_s3_client()
    key = _tenant_key(tenant_id, filename)
    try:
        s3.delete_object(Bucket=BUCKET_NAME, Key=key)
        return True
    except ClientError as e:
        print(f"Error deleting guide {filename} for tenant {tenant_id}: {e}")
        return False
