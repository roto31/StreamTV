
from streamtv.streaming.channel_manager import stall_resume_seek_seconds

def test_mid_item_stall_resumes_instead_of_advancing() -> None:
    assert stall_resume_seek_seconds(30.0, 600.0) == 30.0

def test_stall_near_end_advances() -> None:
    assert stall_resume_seek_seconds(550.0, 600.0) is None
