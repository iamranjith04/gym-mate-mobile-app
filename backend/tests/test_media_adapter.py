import io
import os
import unittest
from unittest.mock import MagicMock, patch

from backend import media


class S3AdapterTest(unittest.TestCase):
    def test_private_bucket_operations(self):
        client=MagicMock()
        client.get_object.return_value={"Body":io.BytesIO(b"photo")}
        with patch.dict(os.environ,{"GYM_MATE_STORAGE":"s3","GYM_MATE_S3_BUCKET":"private",
                                    "GYM_MATE_S3_SSE":"AES256"}), patch("backend.media.s3",return_value=client):
            key="1-"+"a"*32+".jpg"
            media.put(key,b"photo")
            client.put_object.assert_called_once_with(Bucket="private",Key=key,Body=b"photo",
                                                      ContentType="image/jpeg",ServerSideEncryption="AES256")
            self.assertEqual(media.get(key),b"photo")
            media.remove(key)
            client.delete_object.assert_called_once_with(Bucket="private",Key=key)
