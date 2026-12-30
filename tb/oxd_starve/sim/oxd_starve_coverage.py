"""Cover points of oxd_starve.

Every situation in the verification table of the spec has an ID. A cover point has this ID
as its name, or the ID with a suffix if a situation needs several points.
"""

LIMIT = 16

POINTS = [
    # 激励约束：等待第 1 拍、第 `LIMIT` − 1 拍和 `force_o` 为 1 的拍得到服务
    "STARVE_ENV_SERVED_1_FIRST",
    "STARVE_ENV_SERVED_1_BEFORE_LIMIT",
    "STARVE_ENV_SERVED_1_FORCED",
    # 参考模型：表中三行
    "STARVE_COUNT_1_RESET",
    "STARVE_COUNT_1_WITHDRAWN",
    "STARVE_COUNT_1_SERVED",
    "STARVE_COUNT_1_LIMIT",
    "STARVE_COUNT_1_OTHER",
    # 参考模型：计到上限后继续等待多拍
    "STARVE_COUNT_2",
    # 参考模型：服务后立即开始下一次等待
    "STARVE_COUNT_3",
    # 断言：恰好等待 `LIMIT` 拍
    "STARVE_FORCE_1",
    # 断言：第 `LIMIT` − 1 拍撤销请求
    "STARVE_FORCE_2",
]

# Situations that this module cannot meet: {ID: reason}. Remove them from POINTS.
EXCLUDED = {}


def sample(cycles, hit):
    """Call hit(name) for every point that the cycles of one directed trace meet.

    A cycle is {"label": str, "index": int, "in": inputs, "out": actual outputs}.
    """
    run = 0         # cycles that the request has waited before this one
    restart = None  # points that count once a complete wait has shown the new count
    forced = 0
    for cycle in cycles:
        x, force = cycle["in"], cycle["out"]["force_o"]
        if run == LIMIT and force and restart:
            for name in restart:
                hit(name)
            restart = None
        if not x["rst_n"]:
            restart = ["STARVE_COUNT_1_RESET"] if run else None
        elif not x["wait_i"]:
            restart = ["STARVE_COUNT_1_WITHDRAWN"] if run else restart
            if run == LIMIT - 1:
                restart.append("STARVE_FORCE_2")
        elif x["served_i"]:
            restart = ["STARVE_COUNT_1_SERVED", "STARVE_COUNT_3"]
            if run == 0:
                restart.append("STARVE_ENV_SERVED_1_FIRST")
            if run == LIMIT - 2:
                restart.append("STARVE_ENV_SERVED_1_BEFORE_LIMIT")
            if force:
                restart.append("STARVE_ENV_SERVED_1_FORCED")
        else:
            if run == LIMIT - 1 and not force:
                hit("STARVE_COUNT_1_OTHER")
            if run == LIMIT and force and not forced:
                hit("STARVE_FORCE_1")
            forced = forced + 1 if force else 0
            if forced == 2:
                hit("STARVE_COUNT_1_LIMIT")
            if forced == 4:
                hit("STARVE_COUNT_2")
            run = min(run + 1, LIMIT)
            continue
        run = forced = 0
