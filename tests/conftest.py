"""테스트 공통 설정.

- 규칙 테스트(test_rules.py): 합성 데이터만 쓰므로 어디서나 실행된다.
- 데이터 테스트(test_data_quality.py): 대회 제공 데이터가 필요하다. 데이터가 있는 프로젝트 폴더를
  환경변수 BIGCON_ROOT로 알려 주면 실행되고, 없으면 건너뛴다.
"""
import importlib
import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))


def load(module_name: str):
    """숫자로 시작하는 스크립트(예: 02_build_card_panel)를 모듈로 불러온다."""
    return importlib.import_module(module_name)


@pytest.fixture(scope="session")
def data_root() -> Path:
    root = Path(os.environ.get("BIGCON_ROOT", REPO))
    if not (root / "data" / "processed" / "panel_daily.csv").exists():
        pytest.skip("대회 데이터 없음 (BIGCON_ROOT에 data/processed/가 있는 폴더를 지정하면 실행)")
    return root
