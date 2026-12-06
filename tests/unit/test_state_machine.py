import pytest
from aituber.core.state_machine import AppState, InvalidStateTransition, StateMachine


def test_basic_ai_flow():
    sm = StateMachine()
    assert sm.state == AppState.IDLE
    sm.start_host_talk()
    assert sm.state == AppState.HOST_TALK_TO_AI
    sm.start_thinking()
    assert sm.state == AppState.AI_THINKING
    sm.start_ai_speaking()
    assert sm.state == AppState.AI_SPEAKING
    sm.finish()
    assert sm.state == AppState.COOLDOWN


def test_invalid_comment_while_thinking():
    sm = StateMachine()
    sm.start_host_talk()
    sm.start_thinking()
    with pytest.raises(InvalidStateTransition):
        sm.start_comment_reading()
