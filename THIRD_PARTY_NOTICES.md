# Third-party components

The Windows demo bundles the Python Software Foundation's CPython 3.11.9
[embedded distribution](https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip).
See runtime/LICENSE.txt. The path file includes the parent application folder.
To rebuild, put the original archive under .private/ and run package_windows.py
from the repository root. The packager uses the Git index and checks the archive hash.


## wechat-chat-export

- Source: https://github.com/zhuzhangxue/wechat-chat-export
- Reviewed commit: `2c49469a91e2f3b0c73a581e15a8ad2db25b7923`
- License: Apache-2.0
- Used for database access sandboxing, selected-conversation row loading,
  sender resolution and message parsing.

The reference source is downloaded separately, not copied into this repository.
Its original license and notices remain in that checkout.

## wechatauto-replica

- Source: https://github.com/fanyuantaier/wechatauto-replica
- Installed version: `1.2.4.4`
- License: Apache-2.0
- Used through the reviewed exporter for local Windows WeChat database reading.

Transitive dependencies are installed into a private virtual environment and are
not bundled in this repository. The voice, media export, OCR, sending and UI
automation capabilities of the reference projects are not enabled by this project.
