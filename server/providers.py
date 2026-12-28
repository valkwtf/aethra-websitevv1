"""Read-only object storage."""
import re

from starlette.responses import RedirectResponse


class R2:
    def __init__(self, account, bucket, access, secret):
        if not (re.fullmatch("[0-9a-f]{32}", account)
                and re.fullmatch("[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", bucket)
                and access and secret):
            raise ValueError("Invalid R2 settings")
        from botocore.config import Config
        from botocore.session import get_session

        self.bucket = bucket
        self.client = get_session().create_client(
            "s3", region_name="auto",
            endpoint_url=f"https://{account}.r2.cloudflarestorage.com",
            aws_access_key_id=access, aws_secret_access_key=secret,
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )

    def download(self, name, ttl=60):
        if name not in ("client.jar", "manifest", "premium.zip") or not 1 <= ttl <= 60:
            raise ValueError("Invalid download")
        url = self.client.generate_presigned_url(
            "get_object", Params={"Bucket": self.bucket, "Key": name}, ExpiresIn=ttl)
        # 303 changes the proof POST to GET and keeps the body on our origin.
        return RedirectResponse(url, status_code=303, headers={"Cache-Control": "private, no-store"})
