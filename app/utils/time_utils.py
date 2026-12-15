from datetime import datetime, date, timezone, timedelta

VN_TZ = timezone(timedelta(hours=7))


def utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def vn_now() -> datetime:
    return datetime.now(VN_TZ)


def vn_today() -> date:
    return datetime.now(VN_TZ).date()


def vn_start_of_today_utc_naive() -> datetime:
    now_vn = datetime.now(VN_TZ)
    start_vn = now_vn.replace(hour=0, minute=0, second=0, microsecond=0)
    return start_vn.astimezone(timezone.utc).replace(tzinfo=None)
