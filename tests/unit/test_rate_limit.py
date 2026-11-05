from nexorq.telegram.rate_limit import UserLimiter


def test_burst_is_per_user_and_tokens_recover_without_unbounded_memory():
    limiter = UserLimiter(burst=2, refill_per_second=1, max_users=2)
    assert limiter.allow(1, now=0)
    assert limiter.allow(1, now=0)
    assert not limiter.allow(1, now=0)
    assert limiter.allow(2, now=0)
    assert limiter.allow(1, now=1)
    for user_id in range(3, 100):
        assert limiter.allow(user_id, now=2)
    assert len(limiter.entries) <= 2
