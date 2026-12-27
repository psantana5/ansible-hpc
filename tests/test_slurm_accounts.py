"""Tests for roles/slurm_accounts/module_utils/slurm_model.py, without Slurm."""

import importlib.util
import unittest
from pathlib import Path

PATH = Path(__file__).resolve().parent.parent / "roles/slurm_accounts/module_utils/slurm_model.py"
spec = importlib.util.spec_from_file_location("slurm_model", PATH)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

CLUSTER = "hpc"

# sacctmgr -nP output of a cluster with only what Slurm makes itself.
EMPTY = dict(
    qos_text="normal||0||||||||\n",
    assoc_text="root||||1||normal|\nroot|root|||1||normal|\n",
    coord_text="root|\n",
    user_text="root|root|Administrator\n",
)

QOS = [
    {"name": "normal", "priority": 100, "max_wall": "1-00:00:00", "max_tres_per_user": {"cpu": 64}},
    {"name": "long", "priority": 10, "max_wall": "7-00:00:00", "max_jobs_per_user": 2,
     "flags": ["DenyOnLimit"]},
]
ACCOUNTS = [{"name": "physics", "description": "Physics department", "fairshare": 100,
             "qos": ["normal", "long"], "default_qos": "normal", "grp_tres": {"cpu": 256},
             "coordinators": ["alice"]}]
USERS = [{"name": "alice", "uid": 1001, "group": "physics", "accounts": ["physics"],
          "default_account": "physics"}]
GROUPS = [{"name": "physics", "gid": 5001}]
PARTITIONS = [{"name": "batch", "default": True},
              {"name": "physics", "nodes": ["nodo01"], "max_time": "7-00:00:00",
               "allow_accounts": ["physics"], "allow_qos": ["normal", "long"]}]


def state(**texts):
    t = dict(EMPTY, **texts)
    return m.parse_state(t["qos_text"], t["assoc_text"], t["coord_text"], t["user_text"])


def argvs(changes):
    return [" ".join(c.argv) for c in changes]


def errors(**override):
    args = dict(qos=QOS, accounts=ACCOUNTS, partitions=PARTITIONS, groups=GROUPS, users=USERS,
                nodes=["nodo01"], legacy=False)
    args.update(override)
    return m.validate(**args)


# What Slurm shows once the lists above are applied.
APPLIED = dict(
    qos_text="normal|normal|100|1-00:00:00||||cpu=64|||\n"
             "long|long|10|7-00:00:00|||||2||DenyOnLimit\n",
    assoc_text="root||||1||normal|\nroot|root|||1||normal|\n"
               "physics|||root|100|cpu=256|long,normal|normal\n"
               "physics|alice|||1||long,normal|normal\n",
    coord_text="root|\nphysics|alice\n",
    user_text="root|root|Administrator\nalice|physics|None\n",
)


def applied():
    s = state(**APPLIED)
    s["accounts"]["physics"]["description"] = "physics department"
    s["accounts"]["root"]["description"] = "default root account"
    return s


class Values(unittest.TestCase):
    def test_times(self):
        self.assertEqual(m.seconds("1-00:00:00"), 86400)
        self.assertEqual(m.seconds("7-0"), 7 * 86400)
        self.assertEqual(m.seconds("2-12"), 2 * 86400 + 12 * 3600)
        self.assertEqual(m.seconds("90"), 90 * 60)
        self.assertEqual(m.seconds("01:30:00"), 5400)
        self.assertEqual(m.seconds("10:30"), 630)
        self.assertIsNone(m.seconds("UNLIMITED"))
        self.assertIsNone(m.seconds(""))
        with self.assertRaises(ValueError):
            m.seconds("a week")
        with self.assertRaises(ValueError):
            m.seconds(43200)

    def test_tres_memory_is_compared_in_mb(self):
        self.assertEqual(m.tres("cpu=8,mem=4G"), {"cpu": "8", "mem": "4096"})
        self.assertEqual(m.tres({"mem": "4096M", "CPU": 8}), {"cpu": "8", "mem": "4096"})
        self.assertEqual(m.tres(""), {})


class Parsing(unittest.TestCase):
    def test_state(self):
        s = applied()
        self.assertEqual(s["qos"]["long"]["max_wall"], 7 * 86400)
        self.assertEqual(s["qos"]["long"]["flags"], frozenset({"DenyOnLimit"}))
        self.assertEqual(s["qos"]["normal"]["max_tres_per_user"], {"cpu": "64"})
        self.assertEqual(s["accounts"]["physics"]["qos"], ("long", "normal"))
        self.assertEqual(s["accounts"]["physics"]["parent"], "root")
        self.assertEqual(s["accounts"]["physics"]["coordinators"], frozenset({"alice"}))
        self.assertIn(("physics", "alice"), s["assocs"])
        self.assertEqual(s["users"]["alice"]["default_account"], "physics")

    def test_partition_associations_are_left_out(self):
        s = state(assoc_text=EMPTY["assoc_text"] + "physics|bob|gpu||1||normal|\n")
        self.assertNotIn(("physics", "bob"), s["assocs"])


class Plan(unittest.TestCase):
    def test_from_scratch_in_order(self):
        changes, unmanaged = m.plan(state(), QOS, ACCOUNTS, USERS, CLUSTER)
        self.assertEqual(argvs(changes), [
            "modify qos where name=normal set Priority=100 MaxWall=1-00:00:00 MaxTRESPerUser=cpu=64",
            "add qos long Priority=10 MaxWall=7-00:00:00 MaxJobsPerUser=2 Flags=DenyOnLimit",
            "add account physics cluster=hpc QOS=long,normal Description=Physics department "
            "Fairshare=100 GrpTRES=cpu=256 DefaultQOS=normal",
            "add user alice account=physics cluster=hpc DefaultAccount=physics",
            "add coordinator account=physics names=alice",
        ])
        self.assertEqual(unmanaged, [])

    def test_nothing_to_do_once_applied(self):
        changes, unmanaged = m.plan(applied(), QOS, ACCOUNTS, USERS, CLUSTER)
        self.assertEqual(argvs(changes), [])
        self.assertEqual(unmanaged, [])

    def test_descriptions_are_compared_without_case(self):
        changes, _ = m.plan(applied(), QOS, [dict(ACCOUNTS[0], description="PHYSICS Department")],
                            USERS, CLUSTER)
        self.assertEqual(argvs(changes), [])

    def test_changed_limit(self):
        qos = [dict(QOS[0], max_tres_per_user={"cpu": 32}), QOS[1]]
        changes, _ = m.plan(applied(), qos, ACCOUNTS, USERS, CLUSTER)
        self.assertEqual(argvs(changes), ["modify qos where name=normal set MaxTRESPerUser=cpu=32"])

    def test_removed_limits_are_cleared(self):
        long = {k: v for k, v in QOS[1].items() if k not in ("max_jobs_per_user", "flags", "priority")}
        changes, _ = m.plan(applied(), [QOS[0], long], ACCOUNTS, USERS, CLUSTER)
        self.assertEqual(argvs(changes),
                         ["modify qos where name=long set Priority=0 MaxJobsPerUser=-1 Flags=-1"])

    def test_removed_tres_is_cleared(self):
        account = {k: v for k, v in ACCOUNTS[0].items() if k != "grp_tres"}
        qos = [{k: v for k, v in QOS[0].items() if k != "max_tres_per_user"}, QOS[1]]
        changes, _ = m.plan(applied(), qos, [account], USERS, CLUSTER)
        self.assertEqual(argvs(changes), [
            "modify qos where name=normal set MaxTRESPerUser=cpu=-1",
            "modify account where name=physics cluster=hpc set GrpTRES=cpu=-1",
        ])

    def test_removed_account_settings_go_back_to_defaults(self):
        account = {"name": "physics", "description": "physics department", "coordinators": ["alice"]}
        changes, _ = m.plan(applied(), QOS, [account], USERS, CLUSTER)
        self.assertEqual(argvs(changes), [
            "modify account where name=physics cluster=hpc set QOS= Fairshare=-1 GrpTRES=cpu=-1 "
            "DefaultQOS=-1",
        ])

    def test_moving_a_user(self):
        accounts = ACCOUNTS + [{"name": "chemistry"}]
        users = [dict(USERS[0], accounts=["chemistry"], default_account="chemistry", group="chemistry")]
        changes, unmanaged = m.plan(applied(), QOS, [dict(accounts[0], coordinators=[]), accounts[1]],
                                    users, CLUSTER)
        self.assertEqual(argvs(changes), [
            "add account chemistry cluster=hpc",
            "add user alice account=chemistry cluster=hpc",
            "modify user where name=alice cluster=hpc set DefaultAccount=chemistry",
            "delete coordinator account=physics names=alice",
            "delete user where name=alice account=physics cluster=hpc",
        ])
        self.assertEqual([c.step for c in changes], [2, 3, 4, 4, 5])
        self.assertEqual(changes[-1].user, "alice")

    def test_two_accounts_default_first(self):
        accounts = ACCOUNTS + [{"name": "chemistry"}]
        users = [dict(USERS[0], accounts=["chemistry", "physics"], default_account="physics")]
        changes, _ = m.plan(state(), QOS, accounts, users, CLUSTER)
        adds = [a for a in argvs(changes) if a.startswith("add user")]
        self.assertEqual(adds, ["add user alice account=physics cluster=hpc DefaultAccount=physics",
                                "add user alice account=chemistry cluster=hpc"])

    def test_parents_come_first(self):
        accounts = [{"name": "theory", "parent": "physics"}, {"name": "physics"}]
        changes, _ = m.plan(state(), [], accounts, [], CLUSTER)
        self.assertEqual(argvs(changes), ["add account physics cluster=hpc",
                                          "add account theory cluster=hpc Parent=physics"])

    def test_admin_level(self):
        changes, _ = m.plan(applied(), QOS, ACCOUNTS, [dict(USERS[0], admin_level="Operator")], CLUSTER)
        self.assertEqual(argvs(changes), ["modify user where name=alice cluster=hpc set AdminLevel=Operator"])


class Prune(unittest.TestCase):
    EXTRA = dict(
        APPLIED,
        qos_text=APPLIED["qos_text"] + "old|old|0||||||||\n",
        assoc_text=APPLIED["assoc_text"] + "extra|||root|1||normal|\nextra|alice|||1||normal|\n"
                   "extra|bob|||1||normal|\nsub|||extra|1||normal|\n",
        user_text=APPLIED["user_text"] + "bob|extra|None\n",
    )

    def current(self):
        s = state(**self.EXTRA)
        s["accounts"]["physics"]["description"] = "physics department"
        s["accounts"]["root"]["description"] = "default root account"
        return s

    def test_off_reports_and_removes_nothing(self):
        changes, unmanaged = m.plan(self.current(), QOS, ACCOUNTS, USERS, CLUSTER, prune=False)
        self.assertEqual(argvs(changes), [])
        self.assertEqual(unmanaged, ["user alice in account extra", "user bob in account extra",
                                     "account extra", "account sub", "QOS old"])

    def test_on_removes_children_first_and_spares_root_and_normal(self):
        # normal is left out of the lists, but Slurm made it, so it stays. The
        # users in extra go with the account.
        changes, unmanaged = m.plan(self.current(), QOS[1:], ACCOUNTS, USERS, CLUSTER, prune=True)
        self.assertEqual(argvs(changes), [
            "delete account where name=sub",
            "delete account where name=extra",
            "delete qos where name=old",
        ])
        self.assertEqual(unmanaged, [])


    def test_accounts_without_association(self):
        s = applied()
        s["orphans"] = ["lost", "physics"]
        changes, unmanaged = m.plan(s, QOS, ACCOUNTS, USERS, CLUSTER, prune=False)
        self.assertEqual((argvs(changes), unmanaged), ([], ["account lost"]))
        changes, unmanaged = m.plan(s, QOS, ACCOUNTS, USERS, CLUSTER, prune=True)
        self.assertEqual((argvs(changes), unmanaged), (["delete account where name=lost"], []))


class Validation(unittest.TestCase):
    def test_the_example_is_fine(self):
        self.assertEqual(errors(), [])

    def check(self, text, **override):
        found = errors(**override)
        self.assertTrue(any(text in e for e in found), "%r not in %r" % (text, found))

    def test_legacy_slurm_groups(self):
        self.check("docs/upgrading.md", legacy=True)

    def test_upper_case_names(self):
        self.check("account name 'Physics'", accounts=[dict(ACCOUNTS[0], name="Physics")])
        self.check("QOS name 'Long'", qos=[QOS[0], dict(QOS[1], name="Long")])

    def test_duplicates(self):
        self.check("Account physics is listed more than once", accounts=ACCOUNTS * 2)
        self.check("QOS long is listed more than once", qos=QOS + [QOS[1]])
        self.check("Partition batch is listed more than once", partitions=PARTITIONS + [PARTITIONS[0]])
        self.check("The uid 1001 is used more than once",
                   users=USERS + [dict(USERS[0], name="bob", accounts=[], default_account=None)])
        self.check("The gid 5001 is used more than once", groups=GROUPS + [{"name": "chem", "gid": 5001}])

    def test_root_cannot_be_listed(self):
        self.check("Account root is made by Slurm", accounts=ACCOUNTS + [{"name": "root"}])

    def test_missing_references(self):
        self.check("parent nobody", accounts=[dict(ACCOUNTS[0], parent="nobody")])
        self.check("uses the QOS fast", accounts=[dict(ACCOUNTS[0], qos=["fast"], default_qos=None)])
        self.check("coordinator carol", accounts=[dict(ACCOUNTS[0], coordinators=["carol"])])
        self.check("group chemistry", users=[dict(USERS[0], group="chemistry")])
        self.check("account chemistry", users=[dict(USERS[0], accounts=["chemistry"], default_account=None)])
        self.check("node nodo02", partitions=[dict(PARTITIONS[1], nodes=["nodo02"])])
        self.check("allows the account chemistry", partitions=[dict(PARTITIONS[1], allow_accounts=["chemistry"])])
        self.check("allows the QOS fast", partitions=[dict(PARTITIONS[1], allow_qos=["fast"])])

    def test_coordinator_needs_an_account(self):
        self.check("who is in no account",
                   users=USERS + [{"name": "bob", "uid": 1002, "group": "physics"}],
                   accounts=[dict(ACCOUNTS[0], coordinators=["bob"])])

    def test_parent_cycle(self):
        self.check("each other's parents",
                   accounts=[{"name": "a", "parent": "b"}, {"name": "b", "parent": "a"}], users=[])

    def test_defaults(self):
        self.check("default_account chemistry", users=[dict(USERS[0], default_account="chemistry")])
        self.check("needs a default_account",
                   accounts=ACCOUNTS + [{"name": "chemistry"}],
                   users=[dict(USERS[0], accounts=["physics", "chemistry"], default_account=None)])
        self.check("default_qos long", accounts=[dict(ACCOUNTS[0], qos=["normal"], default_qos="long")])

    def test_bad_values(self):
        self.check("unknown flag DenyOnLimits", qos=[QOS[0], dict(QOS[1], flags=["DenyOnLimits"])])
        self.check("not a Slurm time", qos=[dict(QOS[0], max_wall="a day"), QOS[1]])

    def test_times_must_be_quoted(self):
        # max_wall: 12:00:00 without quotes, as YAML reads it.
        self.check("QOS normal has max_wall 43200, a number", qos=[dict(QOS[0], max_wall=43200), QOS[1]])
        self.check("Partition physics has max_time 90, a number", partitions=[dict(PARTITIONS[1], max_time=90)])
        self.check("fairshare 0", accounts=[dict(ACCOUNTS[0], fairshare=0)])
        self.check("admin_level Root", users=[dict(USERS[0], admin_level="Root")])
        self.check("Only one partition can be the default",
                   partitions=[PARTITIONS[0], dict(PARTITIONS[1], default=True)])

    def test_partition_caps_max_wall(self):
        self.check("QOS long has max_wall 7-00:00:00, longer than max_time 1-00:00:00",
                   partitions=[dict(PARTITIONS[1], max_time="1-00:00:00")])
        # With PartitionTimeLimit, or when the partition does not allow the QOS, it is fine.
        qos = [QOS[0], dict(QOS[1], flags=["DenyOnLimit", "PartitionTimeLimit"])]
        self.assertEqual(errors(qos=qos, partitions=[dict(PARTITIONS[1], max_time="1-00:00:00")]), [])
        self.assertEqual(errors(partitions=[dict(PARTITIONS[1], max_time="1-00:00:00", allow_qos=["normal"])]),
                         [])


if __name__ == "__main__":
    unittest.main()
