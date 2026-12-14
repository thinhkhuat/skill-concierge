"""What an INCREMENTAL reindex must leave behind when a skill moves, changes, or goes away.

Each test builds a small index in its own scratch collection on the suite's ephemeral
owner, changes the discovered skill set the way a real event would, reindexes without
`force`, and reads the stored points back. The embedder is a deterministic fake: these
tests are about which points exist and what their payloads say, not about vectors.
"""
import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from skill_search import server
from skill_search import skills_discovery as sd

DESC = "Deploys the web app to production. Use when shipping a release"


def _skill(name, scope="personal", path=None, desc=DESC, body="Body text."):
    return {"name": name, "description": desc, "body": body, "scope": scope,
            "path": path or f"/skills/{name}/SKILL.md"}


REAL_VOLUME_IDENTITY = sd.volume_identity


@pytest.fixture(autouse=True)
def every_volume_has_an_identity(monkeypatch):
    """Some filesystems give a volume no identity (FAT, a container's overlay), and the
    engine then rightly prunes nothing there. These tests are about what happens when an
    identity exists, so the volume the temp folder sits on always has one."""
    monkeypatch.setattr(sd, "volume_identity",
                        lambda mount: REAL_VOLUME_IDENTITY(mount) or "the-test-volume")


@pytest.fixture
def volumes_file(tmp_path):
    """Where this test's index keeps the volume of each project root it has indexed."""
    return tmp_path / "project-volumes.json"


@pytest.fixture
def index(monkeypatch, volumes_file):
    """The mutable list of skills discovery will report, wired to a scratch collection."""
    collection = f"incremental_reindex_test_{os.getpid()}"
    skills = []
    monkeypatch.setattr(server, "PROJECT_VOLUMES_PATH", volumes_file)
    monkeypatch.setattr(server, "discover_skills", lambda: [dict(s) for s in skills])
    monkeypatch.setattr(server, "COLLECTION", collection)
    monkeypatch.setattr(server, "embed_batch",
                        lambda texts: [[float(len(t) % 7 + 1)] + [0.0] * 383 for t in texts])
    monkeypatch.setattr(server, "_write_next_skills_sidecar", lambda s: None)
    monkeypatch.setattr(server, "_write_manifest", lambda n: None)
    yield skills
    try:
        server._qdrant.delete_collection(collection)
    except Exception:
        pass


def _payloads(name=None):
    """Stored payloads, optionally of one skill."""
    points, offset = [], None
    while True:
        page, offset = server._qdrant.scroll(server.COLLECTION, limit=256, offset=offset)
        points += [p["payload"] for p in page]
        if offset is None:
            break
    return [p for p in points if name is None or p["name"] == name]


def _names():
    return {p["name"] for p in _payloads()}


# --- a payload field that drifts while the embedded text stays the same ------

def test_a_moved_skill_gets_its_new_path_without_a_content_change(index):
    """A plugin update moves every skill to a new version folder with the SKILL.md
    byte-identical. The stored `path` is what get_skill and the consult sieve hand out, so
    it has to follow the move even though nothing needs re-embedding for its text."""
    index.append(_skill("plug:mover", scope="plugin", path="/cache/plug/1.0.0/skills/mover/SKILL.md"))
    server.build_index(force=True)

    index[0]["path"] = "/cache/plug/1.1.0/skills/mover/SKILL.md"
    server.build_index()

    base = [p for p in _payloads("plug:mover") if p["kind"] == "base"]
    assert [p["path"] for p in base] == ["/cache/plug/1.1.0/skills/mover/SKILL.md"]


def test_an_edited_description_reaches_every_trigger_point(index):
    """A trigger point carries the skill's description, and search returns the description
    of whichever point ranks best. A trigger whose own phrase did not change still has to
    carry the new description, or the menu shows the old one."""
    index.append(_skill("deployer"))
    server.build_index(force=True)
    assert len([p for p in _payloads("deployer") if p["kind"] == "trigger"]) >= 2

    edited = DESC + ". Also covers database migrations for the app"
    index[0]["description"] = edited
    server.build_index()

    assert {p["description"] for p in _payloads("deployer")} == {edited}


def test_an_unchanged_index_embeds_nothing(index):
    """The payload comparison must not cost the incremental guarantee: a second build over
    the same skills re-embeds no point."""
    index.extend([_skill("one"), _skill("ext:two", scope="plugin")])
    server.build_index(force=True)

    again = server.build_index()

    assert again["embedded"] == 0 and again["deleted"] == 0
    assert again["skipped"] == again["points"] > 0


# --- points whose owning scope can never be reindexed again ----------------

def test_points_of_a_removed_catalog_alias_are_pruned(index, tmp_path, monkeypatch):
    """`catalogs.py remove <alias>` tells the operator the alias's points prune at the next
    reindex (ADR-0031). Removing the alias also removes its scope from the visible set, and
    the prune rule only ever deleted points in a VISIBLE scope, so they stayed forever."""
    root = tmp_path / "catalog"
    root.mkdir()
    config = tmp_path / "catalog-roots.json"
    config.write_text(json.dumps({"gone": {"path": str(root)}}))
    monkeypatch.setattr(sd, "CATALOG_ROOTS_PATH", config)
    index.extend([_skill("gone:demo", scope="catalog:gone"), _skill("stays")])
    server.build_index(force=True)
    assert _names() == {"gone:demo", "stays"}

    config.write_text("{}")          # the operator removed the alias
    del index[0]                     # ...so discovery no longer reports its skills
    stats = server.build_index()

    assert _names() == {"stays"}
    assert stats["deleted"] > 0


@pytest.mark.parametrize("config_text", [
    None,                 # the alias is still configured; only its folder is missing
    "{ this is not json",  # the config cannot be read at all
])
def test_a_catalog_that_is_only_unreadable_keeps_its_points(index, tmp_path, monkeypatch, config_text):
    """An alias the config still names (folder moved, drive unmounted) or a config that
    cannot be parsed says nothing about the operator's intent. Deleting tens of thousands
    of points on that would be a re-embed bill for a typo, so those points stay."""
    root = tmp_path / "catalog"
    root.mkdir()
    config = tmp_path / "catalog-roots.json"
    config.write_text(json.dumps({"away": {"path": str(root)}}))
    monkeypatch.setattr(sd, "CATALOG_ROOTS_PATH", config)
    index.extend([_skill("away:demo", scope="catalog:away"), _skill("stays")])
    server.build_index(force=True)

    shutil.rmtree(root)
    if config_text is not None:
        config.write_text(config_text)
    del index[0]
    server.build_index()

    assert _names() == {"away:demo", "stays"}


def test_points_of_a_deleted_project_are_pruned_and_of_a_live_one_are_not(index, tmp_path):
    """A project skill belongs to the session working in that project, so another session
    must leave it alone. Once the project folder itself is gone (a removed worktree), no
    session can ever own that scope again and its points are unreachable garbage."""
    project_skills = tmp_path / "worktree" / ".claude" / "skills"
    project_skills.mkdir(parents=True)
    index.extend([_skill("proj-skill", scope=f"project:{project_skills}"), _skill("stays")])
    server.build_index(force=True)

    del index[0]                     # this session works elsewhere: the skill is not ours
    server.build_index()
    assert _names() == {"proj-skill", "stays"}        # a live foreign project: untouched

    shutil.rmtree(tmp_path / "worktree")
    server.build_index()
    assert _names() == {"stays"}


def test_a_project_root_this_process_may_not_read_is_not_called_orphaned(tmp_path):
    """A sandboxed reindex gets "permission denied" for another project's folder. That is
    not "the folder is gone", and pruning on it would delete a live session's points."""
    locked = tmp_path / "locked"
    (locked / "project" / ".claude" / "skills").mkdir(parents=True)
    scope = f"project:{locked / 'project' / '.claude' / 'skills'}"
    locked.chmod(0o000)
    try:
        if os.access(locked, os.X_OK):
            pytest.skip("this user can traverse a mode-000 directory (root)")
        assert sd.orphaned_scopes({scope}, {scope: sd.volume_record(tmp_path)}) == set()
    finally:
        locked.chmod(0o700)


def test_machine_wide_scopes_are_never_orphaned(tmp_path):
    """Only a removed catalog alias and a deleted project root qualify. A harness scope
    whose flag is off in THIS session may be on in another one."""
    gone = tmp_path / "gone"
    volume = sd.volume_record(tmp_path)    # every scope gets the same proof: only the kind decides
    scopes = {"personal", "plugin", "codex-plugin", "omp-managed",
              "claude-synced", None, f"zcode-project:{gone}"}
    assert sd.orphaned_scopes(scopes, {scope: volume for scope in scopes if scope}) \
        == {f"zcode-project:{gone}"}


# --- a missing folder is a deleted folder only while its volume is there to ask ------

@pytest.fixture
def volume(tmp_path, monkeypatch):
    """A folder the OS reports as a mounted volume, until the test ejects the disk in it."""
    mount = Path(os.path.realpath(tmp_path)) / "Volumes" / "ext"
    mount.mkdir(parents=True)
    state = {"disk": "disk-A"}             # the disk mounted there now; None while ejected
    real_ismount, real_identity = os.path.ismount, sd.volume_identity

    def here(path):
        return os.fspath(path) == str(mount)

    monkeypatch.setattr(os.path, "ismount", lambda p: (
        here(p) and state["disk"] is not None) or real_ismount(p))
    monkeypatch.setattr(sd, "volume_identity", lambda m: (
        state["disk"] if here(m) else real_identity(m)))

    def eject(leave_stub=False):
        """Take the disk away. Some systems keep an empty folder where it was mounted."""
        state["disk"] = None
        shutil.rmtree(mount)
        if leave_stub:
            mount.mkdir()

    def insert(disk):
        """Mount `disk` at the same mount point. It comes up without the project folder."""
        mount.mkdir(exist_ok=True)
        state["disk"] = disk

    return SimpleNamespace(path=mount, eject=eject, insert=insert)


def _index_then_work_elsewhere(index, scope):
    """Index one skill of `scope`, then stop reporting it, as a session in another project does."""
    index.extend([_skill("proj-skill", scope=scope), _skill("stays")])
    server.build_index(force=True)
    del index[0]


@pytest.mark.parametrize("leaves_stub", [False, True])
def test_points_of_a_project_on_an_unmounted_volume_are_kept(index, volume, leaves_stub):
    """An ejected drive takes the project folder with it, and often its own mount point too.
    From the outside that is exactly what a deleted project looks like. The session that
    works there is only away, and its points must still be there when the drive is back."""
    root = volume.path / "project" / ".claude" / "skills"
    root.mkdir(parents=True)
    _index_then_work_elsewhere(index, f"project:{root}")

    volume.eject(leaves_stub)
    server.build_index()

    assert _names() == {"proj-skill", "stays"}


def test_points_of_a_project_deleted_from_a_mounted_volume_are_pruned(index, volume):
    """The same drive, still attached, with the project folder removed from it. The volume
    is there to ask and says the folder is gone: that is a deletion."""
    root = volume.path / "project" / ".claude" / "skills"
    root.mkdir(parents=True)
    _index_then_work_elsewhere(index, f"project:{root}")

    shutil.rmtree(volume.path / "project")
    server.build_index()

    assert _names() == {"stays"}


def test_points_of_a_project_are_kept_when_another_disk_takes_its_mount_point(index, volume):
    """Two drives with the same name, a re-created disk image, a share remounted to another
    export: something is mounted where the project's drive was, and the project is not on
    it. The project's own drive is only away."""
    root = volume.path / "project" / ".claude" / "skills"
    root.mkdir(parents=True)
    _index_then_work_elsewhere(index, f"project:{root}")

    volume.eject()
    volume.insert("disk-B")
    server.build_index()

    assert _names() == {"proj-skill", "stays"}


def test_points_of_a_project_gone_from_its_own_remounted_disk_are_pruned(index, volume):
    """The same drive, ejected and plugged back in, without the project folder. A remount
    must not look like another disk, or nothing on a removable drive would ever be pruned."""
    root = volume.path / "project" / ".claude" / "skills"
    root.mkdir(parents=True)
    _index_then_work_elsewhere(index, f"project:{root}")

    volume.eject()
    volume.insert("disk-A")
    server.build_index()

    assert _names() == {"stays"}


def test_a_record_that_names_no_volume_identity_keeps_the_points(index, tmp_path, volumes_file):
    """A record written before identities were kept says where a volume was mounted, not
    which volume it was. That cannot rule out another disk, so it proves nothing."""
    root = tmp_path / "worktree" / ".claude" / "skills"
    root.mkdir(parents=True)
    scope = f"project:{root}"
    _index_then_work_elsewhere(index, scope)

    volumes_file.write_text(json.dumps({scope: sd.volume_of(root)}))
    shutil.rmtree(tmp_path / "worktree")
    server.build_index()

    assert _names() == {"proj-skill", "stays"}


def test_points_of_a_project_whose_volume_was_never_recorded_are_kept(index):
    """With no record of the volume a root lived on, a deleted folder and an absent drive
    cannot be told apart. Unknown is not gone."""
    _index_then_work_elsewhere(index, "project:/no/such/volume/project/.claude/skills")

    server.build_index()

    assert _names() == {"proj-skill", "stays"}


@pytest.mark.parametrize("record", [None, "{ this is not json", '["a", "list"]'])
def test_a_lost_or_unreadable_volume_record_keeps_the_points(index, tmp_path, volumes_file, record):
    """The record is a small file and can be lost with the cache or cut short mid-write.
    Losing it must cost the ability to prune, never the points."""
    root = tmp_path / "worktree" / ".claude" / "skills"
    root.mkdir(parents=True)
    _index_then_work_elsewhere(index, f"project:{root}")

    volumes_file.unlink(missing_ok=True)
    if record is not None:
        volumes_file.write_text(record)
    shutil.rmtree(tmp_path / "worktree")
    server.build_index()

    assert _names() == {"proj-skill", "stays"}


def test_a_root_behind_a_permission_error_is_not_called_orphaned(tmp_path, monkeypatch):
    """A parent mount that answers "permission denied" (a sandbox, a locked network share)
    has said nothing about the folder under it, even when that folder really is gone."""
    root = tmp_path / "project" / ".claude" / "skills"      # never created: truly missing
    scope = f"project:{root}"
    asked, real_stat = [], os.stat

    def denied(path, *args, **kwargs):
        if os.fspath(path) == str(root):
            asked.append(path)
            raise PermissionError(13, "Permission denied", str(root))
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", denied)

    assert sd.orphaned_scopes({scope}, {scope: sd.volume_record(tmp_path)}) == set()
    assert asked, "the root was never looked at, so the permission error decided nothing"


def _missing_root_that_reports_each_look(tmp_path, monkeypatch):
    """A project scope whose root was never created, and the list its `os.stat` looks land in."""
    root = tmp_path / "project" / ".claude" / "skills"
    looked, real_stat = [], os.stat

    def stat(path, *args, **kwargs):
        if os.fspath(path) == str(root):
            looked.append(path)
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", stat)
    return f"project:{root}", looked


@pytest.mark.parametrize("mounted_before_the_look", [True, False])
def test_a_volume_that_changes_while_the_root_is_looked_at_proves_nothing(
        tmp_path, monkeypatch, mounted_before_the_look):
    """A drive ejected mid-check answers "mounted" first and "no such folder" a moment
    later. A drive still mounting at login answers "no such folder" first and "mounted" a
    moment later. In both orders each answer is true and together they prove nothing."""
    scope, looked = _missing_root_that_reports_each_look(tmp_path, monkeypatch)
    record = sd.volume_record(tmp_path)
    monkeypatch.setattr(os.path, "ismount", lambda p: bool(looked) != mounted_before_the_look)

    assert sd.orphaned_scopes({scope}, {scope: record}) == set()


@pytest.mark.parametrize("own_disk_before_the_look", [True, False])
def test_a_disk_swapped_while_the_root_is_looked_at_proves_nothing(
        tmp_path, monkeypatch, own_disk_before_the_look):
    """Something is mounted there the whole time, but it is the project's own disk only
    before the look or only after it. The look may have landed on the other one."""
    scope, looked = _missing_root_that_reports_each_look(tmp_path, monkeypatch)
    record = sd.volume_record(tmp_path)
    monkeypatch.setattr(sd, "volume_identity", lambda mount: (
        record["id"] if bool(looked) != own_disk_before_the_look else "another-disk"))

    assert sd.orphaned_scopes({scope}, {scope: record}) == set()


def test_a_root_missing_from_a_volume_that_stays_mounted_is_orphaned(tmp_path):
    """The positive control for the tests above: same missing root, a volume that is there."""
    scope = f"project:{tmp_path / 'project' / '.claude' / 'skills'}"

    assert sd.orphaned_scopes({scope}, {scope: sd.volume_record(tmp_path)}) == {scope}


def _a_volume_root(monkeypatch, folder, total, **stat_fields):
    """Make `os.stat` and `shutil.disk_usage` describe `folder` as a volume root like this."""
    folder.mkdir()
    earlier_stat, earlier_usage = os.stat, shutil.disk_usage
    monkeypatch.setattr(os, "stat", lambda path, *args, **kwargs: (
        SimpleNamespace(**stat_fields) if os.fspath(path) == str(folder)
        else earlier_stat(path, *args, **kwargs)))
    monkeypatch.setattr(shutil, "disk_usage", lambda path: (
        SimpleNamespace(total=total) if os.fspath(path) == str(folder) else earlier_usage(path)))
    return folder


def test_a_volume_identity_follows_the_disk_and_not_the_device_number(tmp_path, monkeypatch):
    """Measured on macOS with two disk images mounted in turn at one mount point: both got
    the same device number, and each kept its own creation time across a remount."""
    disk = _a_volume_root(monkeypatch, tmp_path / "a", 40, st_dev=7, st_birthtime=1000.5)
    another = _a_volume_root(monkeypatch, tmp_path / "b", 40, st_dev=7, st_birthtime=2000.5)
    same_second = _a_volume_root(monkeypatch, tmp_path / "c", 80, st_dev=7, st_birthtime=1000.5)

    identities = [REAL_VOLUME_IDENTITY(v) for v in (disk, another, same_second)]

    assert all(identities) and len(set(identities)) == 3      # one device number, three disks
    assert REAL_VOLUME_IDENTITY(disk) == identities[0]        # asked again: the same answer


def test_a_volume_with_no_creation_time_is_identified_by_its_filesystem_uuid(tmp_path, monkeypatch):
    """Linux reports no creation time. udev links each filesystem's UUID to its device node,
    and the device a mount point sits on is known, so the UUID stands in."""
    mount = _a_volume_root(monkeypatch, tmp_path / "mount", 40, st_dev=2049)
    links = tmp_path / "by-uuid"
    links.mkdir()
    monkeypatch.setattr(sd, "_UUID_LINKS", str(links))
    for uuid, device in (("0000-OTHER", 2050), ("1234-ABCD", 2049)):
        (links / uuid).write_text("")
        earlier_stat = os.stat
        monkeypatch.setattr(os, "stat", lambda path, *a, _link=str(links / uuid), _dev=device,
                            _earlier=earlier_stat, **k: (
            SimpleNamespace(st_rdev=_dev) if os.fspath(path) == _link else _earlier(path, *a, **k)))

    assert REAL_VOLUME_IDENTITY(mount) == "uuid:1234-ABCD"


@pytest.mark.parametrize("stat_fields", [
    {"st_dev": 7, "st_birthtime": 0.0},     # FAT and exFAT on macOS: no creation time (measured)
    {"st_dev": 7},                          # Linux with no UUID link for the device (a container)
])
def test_a_volume_that_reports_nothing_to_tell_it_by_has_no_identity(tmp_path, monkeypatch, stat_fields):
    """The device number alone must never stand in: the next disk mounted gets the same one."""
    mount = _a_volume_root(monkeypatch, tmp_path / "mount", 40, **stat_fields)
    monkeypatch.setattr(sd, "_UUID_LINKS", str(tmp_path / "no-such-links"))

    assert REAL_VOLUME_IDENTITY(mount) is None


def test_points_of_a_project_on_a_volume_with_no_identity_are_kept(index, tmp_path, monkeypatch):
    """With nothing to tell a volume by, nobody can say the disk mounted there today is the
    one the project was on. No record is written, and no record means no pruning."""
    monkeypatch.setattr(sd, "volume_identity", lambda mount: None)
    root = tmp_path / "worktree" / ".claude" / "skills"
    root.mkdir(parents=True)
    _index_then_work_elsewhere(index, f"project:{root}")

    shutil.rmtree(tmp_path / "worktree")
    server.build_index()

    assert _names() == {"proj-skill", "stays"}


def test_a_missing_catalog_config_keeps_every_catalog_point(index, tmp_path, monkeypatch):
    """No config file says nothing about which catalogs the operator wants: it may sit on a
    drive that is away, or a sync may not have put it back yet. Only a config that can be
    read and no longer names an alias removes that alias's points."""
    root = tmp_path / "catalog"
    root.mkdir()
    config = tmp_path / "catalog-roots.json"
    config.write_text(json.dumps({"kept": {"path": str(root)}}))
    monkeypatch.setattr(sd, "CATALOG_ROOTS_PATH", config)
    index.extend([_skill("kept:demo", scope="catalog:kept"), _skill("stays")])
    server.build_index(force=True)

    config.unlink()
    del index[0]                     # no config, so discovery reports no catalog skill
    server.build_index()

    assert _names() == {"kept:demo", "stays"}


# --- a run that fails part-way ---------------------------------------------

def test_a_deleted_skill_is_pruned_even_when_embedding_the_rest_fails(index, monkeypatch):
    """Deleting a point needs no embedder. With the delete placed after the embed loop, an
    embedder outage kept every deleted skill searchable for as long as the outage lasted."""
    index.extend([_skill("keeper"), _skill("goner")])
    server.build_index(force=True)

    index.pop()                                  # `goner` was deleted from disk
    index.append(_skill("newcomer"))             # ...and a new skill needs embedding
    calls = []

    def embedder_down(texts):
        calls.append(len(texts))
        raise RuntimeError("embedder down")

    monkeypatch.setattr(server, "embed_batch", embedder_down)
    with pytest.raises(RuntimeError, match="embedder down"):
        server.build_index()

    assert calls                                 # the failure really happened mid-run
    assert _names() == {"keeper"}


def _embedder_down(monkeypatch):
    """A fresh process with no pinned vector size and an embedder that does not answer:
    how a session-start reindex, `--reindex` and `doctor --fix` meet an outage."""
    def down(*args, **kwargs):
        raise RuntimeError("embedder down")

    monkeypatch.delenv("SKILL_VECTOR_SIZE", raising=False)
    monkeypatch.setattr(server, "_vsize", None)
    monkeypatch.setattr(server, "_embed_identity", None)
    monkeypatch.setattr(server, "embed_queries", down)
    monkeypatch.setattr(server, "embed_batch", down)


def test_a_deleted_skill_is_pruned_when_the_embedder_is_down_from_the_start(index, monkeypatch):
    """The test above fails the embedder mid-run, in a process that already knows the vector
    size. A fresh process asks the embedder for that size first, so an outage stopped the
    run before the delete and the deleted skill stayed searchable all the same."""
    index.extend([_skill("keeper"), _skill("goner")])
    server.build_index(force=True)

    index.pop()                                  # `goner` was deleted from disk
    _embedder_down(monkeypatch)
    with pytest.raises(RuntimeError, match="embedder down"):
        server.build_index()

    assert _names() == {"keeper"}


def test_a_rebuild_with_the_embedder_down_leaves_the_old_index_in_place(index, monkeypatch):
    """A full rebuild drops the collection and embeds everything again. With no embedder
    there is nothing to put back, so the drop must not happen."""
    index.extend([_skill("keeper"), _skill("other")])
    server.build_index(force=True)

    _embedder_down(monkeypatch)
    with pytest.raises(RuntimeError, match="embedder down"):
        server.build_index(force=True)

    assert _names() == {"keeper", "other"}


def test_shared_project_skill_remains_visible_and_not_dark_across_sibling_projects(tmp_path, monkeypatch):
    """When Project A and Project B both carry `shared-tool` on disk (e.g. two Orca bots
    sharing `.agents/skills/*`), Qdrant keeps one point scoped to whichever reindexed last.
    Project B must still see `shared-tool` in `_indexed_names()`, `_health()` (not dark),
    and `_scope_filter()`, while genuinely unindexed `only-b` stays dark and `only-a` stays hidden."""
    collection = f"shared_project_twin_{os.getpid()}"
    personal = tmp_path / "personal"
    personal.mkdir()
    proj_a = tmp_path / "bot-a" / ".agents" / "skills"
    proj_b = tmp_path / "bot-b" / ".agents" / "skills"
    for root, names in ((proj_a, ("shared-tool", "only-a")), (proj_b, ("shared-tool", "only-b"))):
        for n in names:
            d = root / n
            d.mkdir(parents=True)
            (d / "SKILL.md").write_text(f"---\nname: {n}\ndescription: {n} helper\n---\nbody\n", encoding="utf-8")

    monkeypatch.setattr(server, "COLLECTION", collection)
    monkeypatch.setattr(server, "PROJECT_VOLUMES_PATH", tmp_path / "project-volumes.json")
    monkeypatch.setattr(server, "META_PATH", tmp_path / "meta.json")
    monkeypatch.setattr(server, "embed_batch",
                        lambda texts: [[1.0] + [0.0] * 383 for _ in texts])
    monkeypatch.setattr(server, "embed_queries",
                        lambda texts: [[1.0] + [0.0] * 383 for _ in texts])
    monkeypatch.setattr(server, "_write_next_skills_sidecar", lambda s: None)
    monkeypatch.setattr(sd, "PERSONAL_ROOT", personal)
    monkeypatch.setattr(sd, "PLUGIN_GLOB", str(tmp_path / "none" / "**" / "SKILL.md"))

    try:
        # Index from Project A
        monkeypatch.setattr(sd, "ZCODE_AGENTS_PROJECT_ROOT", proj_a)
        monkeypatch.setattr(sd, "SKILL_DIRS", [personal, proj_a])
        server.build_index(force=True)

        # Switch session view to Project B without reindexing from B
        monkeypatch.setattr(sd, "ZCODE_AGENTS_PROJECT_ROOT", proj_b)
        monkeypatch.setattr(sd, "SKILL_DIRS", [personal, proj_b])
        indexed = server._indexed_names()
        assert "shared-tool" in indexed
        assert "only-a" not in indexed
        assert "only-b" not in indexed

        rep = server._health()
        assert rep["dark_skills"] == ["only-b"]
        assert rep["stale_points"] == []

        hits = server._qdrant.query_groups(
            collection, [1.0] + [0.0] * 383, group_by="name", limit=10, filter=server._scope_filter()
        )
        hit_names = {(g["hits"][0]["payload"] or {}).get("name") for g in hits if g.get("hits")}
        assert "shared-tool" in hit_names
        assert "only-a" not in hit_names
    finally:
        try:
            server._qdrant.delete_collection(collection)
        except Exception:
            pass
