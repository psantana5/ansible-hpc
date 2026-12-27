# Pure functions for the slurm_accounts role: checking the account model,
# reading sacctmgr output, and working out which sacctmgr commands turn the
# current state into the wanted one. Nothing here runs a command, so the unit
# tests in tests/test_slurm_accounts.py need no Slurm.
#
# Field names and the -1 that clears a limit are from the sacctmgr man page of
# Slurm 22.05.

import re

QOS_FLAGS = {
    "DenyOnLimit", "EnforceUsageThreshold", "NoDecay", "NoReserve", "OverPartQOS",
    "PartitionMaxNodes", "PartitionMinNodes", "PartitionTimeLimit",
    "RequiresReservation", "UsageFactorSafe",
}
ADMIN_LEVELS = {"None", "Operator", "Admin"}
# Slurm makes these itself. The role never removes them.
BUILTIN_ACCOUNTS = {"root"}
BUILTIN_QOS = {"normal"}

# Inventory key: (sacctmgr name, kind). The order is the order of the columns
# in QOS_FORMAT, after name.
QOS_FIELDS = {
    "description": ("Description", "text"),
    "priority": ("Priority", "priority"),
    "max_wall": ("MaxWall", "time"),
    "grp_jobs": ("GrpJobs", "int"),
    "grp_tres": ("GrpTRES", "tres"),
    "max_tres_per_job": ("MaxTRES", "tres"),
    "max_tres_per_user": ("MaxTRESPerUser", "tres"),
    "max_jobs_per_user": ("MaxJobsPerUser", "int"),
    "max_submit_jobs_per_user": ("MaxSubmitJobsPerUser", "int"),
    "flags": ("Flags", "flags"),
}
QOS_FORMAT = "name,description,priority,maxwall,grpjobs,grptres,maxtres,maxtrespu,maxjobspu,maxsubmitpu,flags"
ASSOC_FORMAT = "account,user,partition,parentname,fairshare,grptres,qos,defaultqos"
COORD_FORMAT = "account,coordinators"
USER_FORMAT = "user,defaultaccount,adminlevel"

NAME_RE = re.compile(r"^[a-z0-9_][a-z0-9_.-]*$")
USER_RE = re.compile(r"^[a-z_][a-z0-9_.-]*$")
TIME_RE = re.compile(r"^(?:(\d+)-)?(\d+)(?::(\d+))?(?::(\d+))?$")
MEM_RE = re.compile(r"^(\d+(?:\.\d+)?)([KMGTP]?)$", re.IGNORECASE)


# Values

def seconds(value):
    """Slurm time (minutes, MM:SS, HH:MM:SS, D-HH, D-HH:MM, D-HH:MM:SS) in
    seconds. None for unset, UNLIMITED or INFINITE."""
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        # YAML reads 12:00:00 without quotes as the number 43200, which Slurm
        # would take as minutes.
        raise ValueError("not a quoted Slurm time: %r" % (value,))
    text = value.strip()
    if text.upper() in ("UNLIMITED", "INFINITE"):
        return None
    m = TIME_RE.match(text)
    if not m:
        raise ValueError("not a Slurm time: %r" % value)
    days, a, b, c = m.groups()
    parts = [int(x) for x in (a, b, c) if x is not None]
    if days is not None:
        # D-HH, D-HH:MM or D-HH:MM:SS
        parts += [0] * (3 - len(parts))
        h, mi, s = parts
        return ((int(days) * 24 + h) * 60 + mi) * 60 + s
    if len(parts) == 1:
        return parts[0] * 60
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    h, mi, s = parts
    return (h * 60 + mi) * 60 + s


def tres(value):
    """{"cpu": 64, "mem": "4G"} or "cpu=64,mem=4G" as {"cpu": "64", "mem": "4096"},
    with memory in MB, so that both sides compare equal."""
    if not value:
        return {}
    if isinstance(value, str):
        value = dict(item.split("=", 1) for item in value.split(","))
    out = {}
    for key, amount in value.items():
        key = str(key).lower()
        amount = str(amount)
        if key == "mem":
            m = MEM_RE.match(amount)
            if not m:
                raise ValueError("not a memory size: %r" % amount)
            factor = {"": 1, "K": 1 / 1024, "M": 1, "G": 1024, "T": 1024 ** 2, "P": 1024 ** 3}
            amount = str(int(float(m.group(1)) * factor[m.group(2).upper()]))
        out[key] = amount
    return out


def flags(value):
    if not value:
        return frozenset()
    if isinstance(value, str):
        value = value.split(",")
    return frozenset(v for v in value if v)


def integer(value):
    if value is None or value == "":
        return None
    return int(value)


def normalize(kind, value):
    if kind == "text":
        return None if value is None else str(value).lower()
    if kind == "time":
        return seconds(value)
    if kind == "tres":
        return tres(value)
    if kind == "flags":
        return flags(value)
    if kind == "priority":
        # Slurm shows 0 for a QOS without a priority.
        return integer(value) or 0
    return integer(value)


# Checking the model

def _time_error(what, key, value):
    if value is None:
        return None
    if not isinstance(value, str):
        return ("%s has %s %r, a number. Write the time in quotes, such as \"12:00:00\". "
                "YAML reads 12:00:00 without quotes as 43200, which Slurm takes as minutes."
                % (what, key, value))
    try:
        seconds(value)
    except ValueError:
        return "%s has %s %r, which is not a Slurm time." % (what, key, value)
    return None


def _dupes(names):
    seen, dupes = set(), []
    for n in names:
        if n in seen and n not in dupes:
            dupes.append(n)
        seen.add(n)
    return dupes


def validate(qos, accounts, partitions, groups, users, nodes, legacy=False):
    """All the errors in the model, as sentences. Empty when it is fine."""
    errors = []
    if legacy:
        errors.append(
            "slurm_groups is set, but it has been replaced by cluster_groups, cluster_users, "
            "slurm_accounts and slurm_qos. See docs/upgrading.md.")

    qos_names = [q.get("name") for q in qos]
    account_names = [a.get("name") for a in accounts]
    group_names = [g.get("name") for g in groups]
    user_names = [u.get("name") for u in users]
    known_qos = set(qos_names) | BUILTIN_QOS
    known_accounts = set(account_names) | BUILTIN_ACCOUNTS
    qos_by_name = {q.get("name"): q for q in qos}

    for what, names, pattern in (("QOS", qos_names, NAME_RE), ("account", account_names, NAME_RE),
                                 ("group", group_names, USER_RE), ("user", user_names, USER_RE)):
        for n in names:
            if not isinstance(n, str) or not pattern.match(n):
                errors.append("%s name %r must be lower case letters, digits, '_', '.' or '-'. "
                              "Slurm stores names in lower case." % (what, n))
        for n in _dupes(names):
            errors.append("%s %s is listed more than once." % (what[0].upper() + what[1:], n))
    for n in _dupes([p.get("name") for p in partitions]):
        errors.append("Partition %s is listed more than once." % n)
    for n in BUILTIN_ACCOUNTS & set(account_names):
        errors.append("Account %s is made by Slurm and cannot be listed." % n)
    for what, items, key in (("gid", groups, "gid"), ("uid", users, "uid")):
        for n in _dupes([i.get(key) for i in items]):
            errors.append("The %s %s is used more than once." % (what, n))

    for q in qos:
        for f in flags(q.get("flags")) - QOS_FLAGS:
            errors.append("QOS %s has the unknown flag %s." % (q.get("name"), f))
        error = _time_error("QOS %s" % q.get("name"), "max_wall", q.get("max_wall"))
        if error:
            errors.append(error)

    for a in accounts:
        name = a.get("name")
        parent = a.get("parent", "root")
        if parent not in known_accounts:
            errors.append("Account %s has the parent %s, which is not in slurm_accounts." % (name, parent))
        for q in a.get("qos") or []:
            if q not in known_qos:
                errors.append("Account %s uses the QOS %s, which is not in slurm_qos." % (name, q))
        default_qos = a.get("default_qos")
        if default_qos is not None:
            allowed = a.get("qos") or known_qos
            if default_qos not in allowed:
                errors.append("Account %s has default_qos %s, which is not in its qos." % (name, default_qos))
        for c in a.get("coordinators") or []:
            if c not in user_names:
                errors.append("Account %s has the coordinator %s, who is not in cluster_users." % (name, c))
            elif not users[user_names.index(c)].get("accounts"):
                errors.append("Account %s has the coordinator %s, who is in no account, so Slurm does "
                              "not know them." % (name, c))
        fs = a.get("fairshare")
        if fs is not None and fs != "parent" and not (isinstance(fs, int) and fs > 0):
            errors.append("Account %s has fairshare %r. Use a number above 0, or parent." % (name, fs))

    parents = {a.get("name"): a.get("parent", "root") for a in accounts}
    for start in parents:
        seen, node = [], start
        while node in parents and node not in seen:
            seen.append(node)
            node = parents[node]
        if node in seen and node == start:
            errors.append("Accounts %s are each other's parents." % " -> ".join(seen + [start]))

    for u in users:
        name = u.get("name")
        if u.get("group") not in group_names:
            errors.append("User %s has the group %s, which is not in cluster_groups." % (name, u.get("group")))
        user_accounts = u.get("accounts") or []
        for acc in user_accounts:
            if acc not in known_accounts:
                errors.append("User %s is in the account %s, which is not in slurm_accounts." % (name, acc))
        default = u.get("default_account")
        if default is not None and default not in user_accounts:
            errors.append("User %s has default_account %s, which is not in their accounts." % (name, default))
        if user_accounts and default is None and len(user_accounts) > 1:
            errors.append("User %s is in more than one account and needs a default_account." % name)
        level = u.get("admin_level", "None")
        if level not in ADMIN_LEVELS:
            errors.append("User %s has admin_level %s. Use None, Operator or Admin." % (name, level))

    defaults = [p.get("name") for p in partitions if p.get("default")]
    if len(defaults) > 1:
        errors.append("Only one partition can be the default, not %s." % ", ".join(defaults))
    for p in partitions:
        pname = p.get("name")
        for n in p.get("nodes") or []:
            if n not in nodes:
                errors.append("Partition %s has the node %s, which is not in the compute group." % (pname, n))
        for acc in p.get("allow_accounts") or []:
            if acc not in known_accounts:
                errors.append("Partition %s allows the account %s, which is not in slurm_accounts." % (pname, acc))
        for q in p.get("allow_qos") or []:
            if q not in known_qos:
                errors.append("Partition %s allows the QOS %s, which is not in slurm_qos." % (pname, q))
        error = _time_error("Partition %s" % pname, "max_time", p.get("max_time"))
        if error:
            errors.append(error)
            continue
        limit = seconds(p.get("max_time"))
        if limit is None:
            continue
        # Without PartitionTimeLimit, the partition's MaxTime caps the QOS's
        # MaxWall, so a longer max_wall would never apply.
        for qname in p.get("allow_qos") or qos_names:
            q = qos_by_name.get(qname)
            if not q or "PartitionTimeLimit" in flags(q.get("flags")):
                continue
            try:
                wall = seconds(q.get("max_wall"))
            except ValueError:
                continue
            if wall is not None and wall > limit:
                errors.append(
                    "QOS %s has max_wall %s, longer than max_time %s of partition %s, which caps it. "
                    "Lower max_wall, raise max_time, or give the QOS the PartitionTimeLimit flag."
                    % (qname, q.get("max_wall"), p.get("max_time"), pname))
    return errors


# Reading sacctmgr -nP output

def _rows(text, width):
    for line in text.splitlines():
        if not line.strip():
            continue
        cells = line.split("|")
        cells += [""] * (width - len(cells))
        yield cells[:width]


def parse_qos(text):
    keys = list(QOS_FIELDS)
    out = {}
    for cells in _rows(text, len(keys) + 1):
        name, values = cells[0], cells[1:]
        out[name] = {k: normalize(QOS_FIELDS[k][1], v) for k, v in zip(keys, values)}
    return out


def parse_state(qos_text, assoc_text, coord_text, user_text):
    """The current state as plain data, from the four sacctmgr listings."""
    accounts, assocs = {}, set()
    for account, user, partition, parent, fairshare, grptres, qos, defqos in _rows(assoc_text, 8):
        if partition:
            # Per-partition associations are not managed.
            continue
        if user:
            assocs.add((account, user))
            continue
        accounts[account] = {
            "parent": parent or None,
            "fairshare": fairshare if fairshare == "parent" else integer(fairshare),
            "grp_tres": tres(grptres),
            "qos": tuple(sorted(q for q in qos.split(",") if q)),
            "default_qos": defqos or None,
            "coordinators": frozenset(),
            "description": None,
        }
    for account, coordinators in _rows(coord_text, 2):
        if account in accounts:
            accounts[account]["coordinators"] = frozenset(c for c in coordinators.split(",") if c)
    users = {}
    for user, default, level in _rows(user_text, 3):
        users[user] = {"default_account": default or None, "admin_level": level or "None"}
    return {"qos": parse_qos(qos_text), "accounts": accounts, "assocs": assocs, "users": users}


def parse_descriptions(text):
    """sacctmgr -nP show account format=account,description"""
    return {a: d.lower() for a, d in _rows(text, 2)}


# Working out the changes

class Change(object):
    """One sacctmgr command. step is the order it runs in, and removals
    remember which user and account they are about."""

    def __init__(self, step, argv, summary, user=None, account=None):
        self.step, self.argv, self.summary = step, argv, summary
        self.user, self.account = user, account

    def __repr__(self):
        return "Change(%r)" % (self.argv,)


def _value(kind, raw):
    if kind == "flags":
        return ",".join(sorted(flags(raw)))
    if kind == "tres":
        return ",".join("%s=%s" % (k, v) for k, v in sorted(tres(raw).items()))
    return str(raw)


def _settings(fields, wanted, current, defaults):
    """key=value settings that turn current into wanted, for the fields in
    fields. A field missing from wanted is cleared: -1 for limits, as the man
    page says, and the default for the rest. A description is only managed
    when it is set, so Slurm's own text on normal and root stays."""
    out = []
    for key, (name, kind) in fields.items():
        if kind == "text" and wanted.get(key) is None:
            continue
        raw = wanted.get(key, defaults.get(key))
        want = normalize(kind, raw)
        have = current.get(key) if current else normalize(kind, None)
        if kind == "tres":
            have = have or {}
            parts = ["%s=%s" % (k, v) for k, v in sorted(tres(raw).items()) if have.get(k) != v]
            parts += ["%s=-1" % k for k in sorted(set(have) - set(want))]
            if parts:
                out.append("%s=%s" % (name, ",".join(parts)))
        elif want != have:
            if raw is None:
                out.append("%s=%s" % (name, "0" if kind == "priority" else "-1"))
            else:
                out.append("%s=%s" % (name, _value(kind, raw)))
    return out


ACCOUNT_FIELDS = {
    "description": ("Description", "text"),
    "parent": ("Parent", "text"),
    "fairshare": ("Fairshare", "fairshare"),
    "grp_tres": ("GrpTRES", "tres"),
    "default_qos": ("DefaultQOS", "text"),
}


def _account_settings(wanted, current):
    out = []
    defaults = {"parent": "root"}
    for key, (name, kind) in ACCOUNT_FIELDS.items():
        raw = wanted.get(key, defaults.get(key))
        if key == "description" and raw is None:
            continue
        if key == "parent" and current is None and raw == "root":
            # New accounts go under root anyway.
            continue
        if kind == "fairshare":
            want = raw if raw == "parent" else (1 if raw is None else int(raw))
            have = current.get(key) if current else 1
            if want != have:
                out.append("Fairshare=%s" % ("-1" if raw is None else raw))
            continue
        if kind == "tres":
            have = (current or {}).get(key) or {}
            want = tres(raw)
            parts = ["%s=%s" % (k, v) for k, v in sorted(want.items()) if have.get(k) != v]
            parts += ["%s=-1" % k for k in sorted(set(have) - set(want))]
            if parts:
                out.append("GrpTRES=%s" % ",".join(parts))
            continue
        want = normalize("text", raw)
        have = (current or {}).get(key)
        if current is None and raw is None:
            continue
        if want != have:
            out.append("%s=%s" % (name, "-1" if raw is None else raw))
    return out


def _order_parents_first(accounts):
    by_name = {a["name"]: a for a in accounts}
    done, out = set(BUILTIN_ACCOUNTS), []

    def visit(name, path=()):
        if name in done or name not in by_name or name in path:
            return
        visit(by_name[name].get("parent", "root"), path + (name,))
        done.add(name)
        out.append(by_name[name])

    for a in accounts:
        visit(a["name"])
    return out


def plan(current, qos, accounts, users, cluster, prune=False):
    """The changes, in the order they have to run, and what is in Slurm but
    not in the lists. With prune, that is removed too, except root and the
    normal QOS."""
    changes, unmanaged = [], []
    where = ["cluster=%s" % cluster]

    # 1. QOS
    for q in qos:
        have = current["qos"].get(q["name"])
        settings = _settings(QOS_FIELDS, q, have, {})
        if have is None:
            new = [s for s in settings if not s.endswith("=-1") and s != "Priority=0"]
            changes.append(Change(1, ["add", "qos", q["name"]] + new, "add QOS %s" % q["name"]))
        elif settings:
            changes.append(Change(1, ["modify", "qos", "where", "name=%s" % q["name"], "set"] + settings,
                                  "change QOS %s" % q["name"]))

    # 2. Accounts, parents first
    for a in _order_parents_first(accounts):
        have = current["accounts"].get(a["name"])
        settings = _account_settings(a, have)
        wanted_qos = tuple(sorted(a.get("qos") or []))
        # QOS goes first, so that DefaultQOS is checked against the new list.
        if have is None:
            if wanted_qos:
                settings.insert(0, "QOS=%s" % ",".join(wanted_qos))
            changes.append(Change(2, ["add", "account", a["name"]] + where + settings,
                                  "add account %s" % a["name"]))
        else:
            parent = current["accounts"].get(a.get("parent", "root"), {})
            if wanted_qos and wanted_qos != have["qos"]:
                settings.insert(0, "QOS=%s" % ",".join(wanted_qos))
            elif not wanted_qos and have["qos"] != parent.get("qos", have["qos"]):
                # An empty QOS= goes back to the parent's QOS.
                settings.insert(0, "QOS=")
            if settings:
                changes.append(Change(2, ["modify", "account", "where", "name=%s" % a["name"]] + where
                                      + ["set"] + settings, "change account %s" % a["name"]))

    # 3. Users and their associations, with the default account first, so a new
    # user starts with the right default.
    for u in users:
        user_accounts = list(u.get("accounts") or [])
        if not user_accounts:
            continue
        default = u.get("default_account") or user_accounts[0]
        user_accounts.sort(key=lambda acc: acc != default)
        for acc in user_accounts:
            if (acc, u["name"]) in current["assocs"]:
                continue
            argv = ["add", "user", u["name"], "account=%s" % acc] + where
            if u["name"] not in current["users"] and acc == default:
                argv.append("DefaultAccount=%s" % default)
            changes.append(Change(3, argv, "add %s to account %s" % (u["name"], acc), u["name"], acc))

    # 4. Default accounts, admin levels and coordinators. A user without an
    # account does not exist in Slurm.
    for u in users:
        if not u.get("accounts"):
            continue
        have = current["users"].get(u["name"])
        settings = []
        default = u.get("default_account") or (u.get("accounts") or [None])[0]
        if have is not None and default and have["default_account"] != default:
            settings.append("DefaultAccount=%s" % default)
        level = u.get("admin_level", "None")
        if (have or {}).get("admin_level", "None") != level:
            settings.append("AdminLevel=%s" % level)
        if settings:
            changes.append(Change(4, ["modify", "user", "where", "name=%s" % u["name"]] + where
                                  + ["set"] + settings, "change user %s" % u["name"], u["name"]))
    for a in accounts:
        have = (current["accounts"].get(a["name"]) or {}).get("coordinators", frozenset())
        want = set(a.get("coordinators") or [])
        for c in sorted(want - have):
            changes.append(Change(4, ["add", "coordinator", "account=%s" % a["name"], "names=%s" % c],
                                  "make %s coordinator of %s" % (c, a["name"])))
        for c in sorted(have - want):
            changes.append(Change(4, ["delete", "coordinator", "account=%s" % a["name"], "names=%s" % c],
                                  "remove %s as coordinator of %s" % (c, a["name"])))

    # 5. Removals
    wanted_users = {u["name"]: set(u.get("accounts") or []) for u in users}
    wanted_accounts = {a["name"] for a in accounts}
    gone_accounts = [] if not prune else [
        a for a in current["accounts"] if a not in wanted_accounts and a not in BUILTIN_ACCOUNTS]
    for acc, user in sorted(current["assocs"]):
        if user == "root" or acc in gone_accounts:
            continue
        if user in wanted_users:
            if acc in wanted_users[user]:
                continue
            # A user who left an account in the lists. Accounts made by hand stay
            # unless prune is on.
            if acc not in wanted_accounts and not prune:
                unmanaged.append("user %s in account %s" % (user, acc))
                continue
        elif not prune:
            unmanaged.append("user %s in account %s" % (user, acc))
            continue
        changes.append(Change(5, ["delete", "user", "where", "name=%s" % user, "account=%s" % acc] + where,
                              "remove %s from account %s" % (user, acc), user, acc))
    for acc in current["accounts"]:
        if acc not in wanted_accounts and acc not in BUILTIN_ACCOUNTS and not prune:
            unmanaged.append("account %s" % acc)
    # Accounts that exist in the database but have no association in this
    # cluster. A listed one gets its association from step 2.
    orphans = sorted(a for a in current.get("orphans", ()) if a not in wanted_accounts
                     and a not in BUILTIN_ACCOUNTS)
    if not prune:
        unmanaged += ["account %s" % a for a in orphans]
    # Children before their parents.
    depth = {}
    for acc in gone_accounts:
        d, node = 0, acc
        while node in current["accounts"] and current["accounts"][node]["parent"] and d < 100:
            node, d = current["accounts"][node]["parent"], d + 1
        depth[acc] = d
    # Without cluster=, so the account itself goes and not only its association
    # here. The roles set up one slurmdbd for one cluster.
    for acc in sorted(gone_accounts, key=lambda a: -depth[a]) + (orphans if prune else []):
        changes.append(Change(5, ["delete", "account", "where", "name=%s" % acc],
                              "remove account %s" % acc, account=acc))
    wanted_qos = {q["name"] for q in qos}
    for name in sorted(current["qos"]):
        if name in wanted_qos or name in BUILTIN_QOS:
            continue
        if prune:
            changes.append(Change(5, ["delete", "qos", "where", "name=%s" % name], "remove QOS %s" % name))
        else:
            unmanaged.append("QOS %s" % name)

    changes.sort(key=lambda c: c.step)
    return changes, unmanaged
