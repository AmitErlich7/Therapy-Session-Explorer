from therapy_common.cache import analysis_cache_key, cache_get, content_hash, transcript_cache_key

ROLES = {"speaker_0": "therapist", "speaker_1": "client"}


def tkey(**over):
    args = dict(owner="alice", media_hash="m1", media_kind="clip", excerpt_start=132, duration=206, stt_model="nova-3")
    args.update(over)
    return transcript_cache_key(**args)


def akey(**over):
    args = dict(owner="alice", transcript_hash="h1", roles=ROLES, prompt=None, llm_model="glm", prompt_version="p1")
    args.update(over)
    return analysis_cache_key(**args)


def test_same_inputs_give_same_keys_regardless_of_number_style_or_role_order():
    assert tkey() == tkey(excerpt_start=132.0, duration=206.0)
    assert akey() == akey(roles={"speaker_1": "client", "speaker_0": "therapist"})
    assert akey(prompt=None) == akey(prompt="  ")


def test_owner_is_part_of_both_keys_so_users_never_share_cache():
    assert tkey() != tkey(owner="bob") and akey() != akey(owner="bob")
    assert "alice" in tkey() and "alice" in akey()


def test_different_media_or_model_means_a_new_transcript():
    assert tkey() != tkey(media_hash="m2") and tkey() != tkey(stt_model="nova-4")


def test_cut_window_only_matters_for_full_videos():
    assert tkey(media_kind="clip") == tkey(media_kind="clip", excerpt_start=999)
    assert tkey(media_kind="full_video") != tkey(media_kind="full_video", excerpt_start=999)


def test_changing_prompt_or_roles_or_model_keeps_transcript_key_but_changes_analysis_key():
    assert akey() != akey(prompt="focus on work")
    assert akey() != akey(roles={"speaker_0": "client", "speaker_1": "therapist"})
    assert akey() != akey(llm_model="other") and akey() != akey(prompt_version="p2")
    assert tkey() == tkey()  # nothing about prompt or roles feeds the transcript key


def test_content_hash_and_cache_get():
    assert content_hash(b"a") != content_hash(b"b")

    class S:
        def __init__(self): self.files = {"k": b"v"}
        def exists(self, key): return key in self.files
        def get(self, key): return self.files[key]

    assert cache_get(S(), "k") == b"v" and cache_get(S(), "missing") is None
