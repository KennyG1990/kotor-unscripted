"""The companion has one controller, regardless of where a method is defined."""
import inspect
from importlib import import_module

from kotor_player2.controller import Controller


def test_controller_exposes_each_extracted_method_exactly_once():
    owners = {}
    for topic in ('memory', 'conversation', 'personality', 'goals', 'initiative', 'tasks',
                  'progression', 'combat', 'voice', 'activities', 'milestones', 'replies', 'health', 'notices'):
        module = import_module('kotor_player2.companion_' + topic)
        methods = []
        for name, value in vars(module).items():
            function = value.__func__ if isinstance(value, staticmethod) else value
            if not inspect.isfunction(function) or function.__module__ != module.__name__:
                continue
            assert name not in owners, (name, owners.get(name), topic)
            owners[name] = topic
            assert vars(Controller)[name] is value
            methods.append(name)
        assert methods, topic
    assert Controller.tick.__module__ == 'kotor_player2.controller'
    assert Controller._journey.__module__ == 'kotor_player2.companion_memory'
    assert Controller._think.__module__ == 'kotor_player2.companion_conversation'
    assert Controller._move_bond.__module__ == 'kotor_player2.companion_personality'


def test_companions_never_share_pending_notices(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from kotor_player2.company import Company
    from kotor_player2.profile import ProfileStore

    company = Company()
    made = []
    try:
        for name in ('one', 'two'):
            profile = ProfileStore(tmp_path / f'{name}.json')
            made.append(Controller(tmp_path, profile, bridge=object(), company=company,
                                   client_factory=lambda key: object()))
        first, second = made
        for i in range(9):
            first._tell(str(i))
        second._tell('second')
        assert first.to_tell == ['3', '4', '5', '6', '7', '8']
        assert second.to_tell == ['second']
    finally:
        for controller in made:
            for value in vars(controller).values():
                if isinstance(value, ThreadPoolExecutor):
                    value.shutdown(wait=True, cancel_futures=True)
            controller.close_memory()
