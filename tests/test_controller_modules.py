"""The companion has one controller, regardless of where a method is defined."""
import inspect
from importlib import import_module

from kotor_player2.controller import Controller


def test_controller_exposes_each_extracted_method_exactly_once():
    owners = {}
    for topic in ('memory', 'conversation', 'personality', 'goals', 'initiative', 'tasks',
                  'progression', 'combat', 'voice', 'activities', 'milestones', 'replies', 'health'):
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
