import time

from botocore.exceptions import BotoCoreError, ClientError
from .storage import client
from .settings import settings

for attempt in range(60):
    try:
        s3 = client()
        try:
            s3.head_bucket(Bucket=settings().s3_bucket)
        except ClientError as exc:
            if str(exc.response['Error']['Code']) not in ('404', 'NoSuchBucket'):
                raise
            s3.create_bucket(Bucket=settings().s3_bucket)
        # Buckets are private by default; remove any public bucket policy.
        s3.delete_bucket_policy(Bucket=settings().s3_bucket)
        print('Private storage ready.')
        break
    except (BotoCoreError, ClientError):
        if attempt == 59:
            raise RuntimeError('STORAGE_INIT_FAILED') from None
        time.sleep(2)
