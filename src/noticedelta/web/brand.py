"""이름은 여기 한 곳에만 둔다 (docs/superpowers/specs/2026-11-30-platform-console-design.md).

플랫폼(소개 홈과 콘솔)과 그 위의 앱(지원사업 정정 알림의 구독자 화면)을 이름으로 나눈다.
템플릿과 시험은 이 상수를 읽고 이름 글자를 직접 적지 않는다. 이름을 바꿀 때는 이 파일만 고친다.

바꿀 때 볼 것: 소개 홈 제목 "앱은 설정 한 장, 나머지는 {PLATFORM_NAME}가 합니다"의 조사 "가"는
이름이 모음으로 끝난다고 보고 붙였다. 받침 있는 이름이면 templates/home.html의 조사도 함께 고친다.
"""

PLATFORM_NAME = "마루"  # 엔진을 바꿔 끼울 플랫폼이라 특정 엔진에 묶이지 않는 이름
PLATFORM_LATIN = "Maru"
APP_NAME = "NoticeDelta"  # 플랫폼 위의 첫 앱(지원사업 정정 알림)
