import boto3
from botocore.config import Config

from .settings import settings


def client(public=False):
    s = settings()
    return boto3.client("s3", endpoint_url=s.s3_public_endpoint if public else s.s3_endpoint,
                        aws_access_key_id=s.s3_access_key.get_secret_value(),
                        aws_secret_access_key=s.s3_secret_key.get_secret_value(),
                        region_name="us-east-1", config=Config(signature_version="s3v4",
                        s3={"addressing_style": "path"}, connect_timeout=5, read_timeout=30,
                        retries={"max_attempts": 2}))


def put(path, key, content_type):
    client().upload_file(str(path), settings().s3_bucket, key,
                         ExtraArgs={"ContentType": content_type})


def get(key, path):
    client().download_file(settings().s3_bucket, key, str(path))


def signed(key, filename):
    return client(public=True).generate_presigned_url("get_object", Params={
        "Bucket": settings().s3_bucket, "Key": key,
        "ResponseContentDisposition": f'attachment; filename="{filename}"'},
        ExpiresIn=settings().result_ttl)
