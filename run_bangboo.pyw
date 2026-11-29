"""방부 실행 파일 (콘솔 창 없이).

더블클릭하거나 Windows 시작 시 자동 실행으로 쓰인다. 어디서 실행되든 방부 폴더를 기준으로 동작한다.
"""

import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
os.chdir(BASE)

from desktop.app import main  # noqa: E402

main()
