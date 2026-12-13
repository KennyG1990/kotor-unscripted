"""Exercise only fake build plans and resource samples."""
import pytest

from tools import checked_native_build as build


OBJECT = 'src/libs/game/CMakeFiles/game.dir/coopcommand.cpp.obj'
COMPILE = 'plan: Building CXX object ' + OBJECT.replace('/', '\\')
GAME = 'plan: Linking CXX static library lib/game.lib'
ENGINE = 'plan: Linking CXX executable bin/engine.exe'
TESTS = 'plan: Linking CXX executable bin/tests.exe'


@pytest.mark.parametrize('free,expected', [
    (10239, []),
    (10240, [['lib/resource.lib']]),
])
def test_resource_link_requires_its_own_reserve_and_cannot_authorize_game(free, expected):
    resource = r'plan: Linking CXX static library lib\resource.lib'
    issued = []
    readings = iter([(free, []), (9000, [])])

    def runner(targets, dry):
        if targets == ['tests', 'engine']:
            assert dry
            return GAME if issued else resource + '\n' + GAME
        if dry:
            return GAME if issued else resource
        issued.append(targets)

    with pytest.raises(build.Hold, match='reserve unavailable'):
        build.build(runner, lambda: next(readings))
    assert issued == expected


@pytest.mark.parametrize('step', ['executable lib/resource.lib', 'static library lib/resources.lib'])
def test_rejects_a_different_resource_link(step):
    with pytest.raises(build.Hold):
        build.plan('plan: Linking CXX ' + step)


def test_one_batch_then_separate_links():
    pending = [COMPILE, GAME, ENGINE, TESTS]
    issued = []

    def runner(targets, dry):
        if targets == ['tests', 'engine']:
            assert dry
            return '\n'.join(pending) if pending else 'ninja: no work to do.'
        if dry:
            return pending[0]
        issued.append(targets)
        pending.pop(0)

    build.build(runner, lambda: (10240, []))
    assert issued == [[OBJECT], ['lib/game.lib'], ['bin/engine.exe'], ['bin/tests.exe']]


@pytest.mark.parametrize('sample', [(10239, []), (None, []), (True, []), (20000, ['engine.exe']),
                                    (20000, ['link.exe'])])
def test_a_good_compile_sample_never_authorizes_a_later_link(sample):
    issued = []
    readings = iter([(12288, []), sample])

    def runner(targets, dry):
        if dry:
            return ENGINE if issued else COMPILE
        issued.append(targets)

    with pytest.raises(build.Hold):
        build.build(runner, lambda: next(readings))
    assert issued == [[OBJECT]]


@pytest.mark.parametrize('text', ['plan: Re-running CMake...', '', 'plan: Linking CXX executable bin/other.exe',
                                  'plan: Building CXX object ../outside.obj', 'ninja: warning: stale',
                                  'plan: Building CXX object C:/test.obj', 'plan: Running generated step',
                                  'plan: Building CXX object src/../other.obj', 'plan: Linking CXX executable lib/game.lib'])
def test_unrecognized_or_unexpected_output_stops_before_build(text):
    def runner(targets, dry):
        assert dry
        return text

    with pytest.raises(build.Hold):
        build.build(runner, lambda: (15000, []))


def test_plan_change_between_checks_does_not_link():
    calls = iter([ENGINE, COMPILE + '\n' + ENGINE])

    def runner(targets, dry):
        assert dry
        return next(calls)

    with pytest.raises(build.Hold):
        build.build(runner, lambda: (12000, []))


def test_no_pending_work_needs_no_compiler():
    calls = []
    build.build(lambda targets, dry: calls.append(dry) or 'ninja: no work to do.', lambda: pytest.fail('unexpected'))
    assert calls == [True]


def test_matching_build_directory_required(tmp_path):
    root = tmp_path.resolve()
    folder = root / 'local/b'
    folder.mkdir(parents=True)
    ninja = root / 'tools/ninja.exe'
    ninja.parent.mkdir()
    ninja.touch()
    (root / 'engine').mkdir()
    contents = (f'CMAKE_HOME_DIRECTORY:INTERNAL={root / "engine"}\n'
                f'CMAKE_CACHEFILE_DIR:INTERNAL={folder}\n'
                f'CMAKE_MAKE_PROGRAM:UNINITIALIZED={ninja}\n'
                'CMAKE_BUILD_TYPE:STRING=Release\nCMAKE_GENERATOR:INTERNAL=Ninja\nCMAKE_PROJECT_NAME:STATIC=reone\n')
    cache = folder / 'CMakeCache.txt'
    cache.write_text(contents)
    assert build.configuration(root) == (folder, ninja)
    for bad in [contents.replace('Release', 'Debug'), contents.replace('engine', 'other'),
                contents.replace(str(folder), str(root)), '']:
        cache.write_text(bad)
        with pytest.raises(build.Hold):
            build.configuration(root)

@pytest.mark.parametrize('link_index', [1, 2, 3])
def test_reserve_loss_immediately_before_each_link(link_index):
    pending = [COMPILE, GAME, ENGINE, TESTS]
    issued = []

    def runner(targets, dry):
        if dry:
            return pending[0]
        issued.append(targets)
        pending.pop(0)

    with pytest.raises(build.Hold):
        build.build(runner, lambda: (10239 if len(issued) == link_index else 20480, []))
    assert len(issued) == link_index


def test_lock_and_revision_are_required_before_execution(monkeypatch):
    monkeypatch.setattr(build.sys, 'platform', 'win32')
    monkeypatch.setattr(build.sys, 'argv', ['build', 'a'*40, '--execute'])
    with pytest.raises(build.Hold, match='lock'):
        build.main()
    monkeypatch.setattr(build.sys, 'argv', ['build', 'a'*40, '--execute', '--lock-held'])
    monkeypatch.setattr(build, 'configuration', lambda root: (root, 'not-run'))
    monkeypatch.setattr(build.subprocess, 'check_output', lambda *a, **kw: 'b'*40)
    with pytest.raises(build.Hold, match='revision'):
        build.main()
