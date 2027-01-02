"""Tools that are known by their name and their first few words: which of their commands destroy something?

One small function for each tool. It gets the command as a Call and the Look that follows it, and says what would be
lost with look.add.
To teach Ghost Text a new tool, write such a function and put the tool's name in front of it with @tool.
"""

import re
from dataclasses import dataclass

from ghost_text.destroys.losses import CLOUD, DATABASE, DISK, OUTSIDE, SERVICE
from ghost_text.destroys.shell import UNKNOWN, Command
from ghost_text.destroys.sql import sql

# An address on this computer. Deleting something there is normal work.
LOCAL = re.compile(
    r"^\s*(\w+://)?([^/@\s]*@)?(localhost|127\.\d+\.\d+\.\d+|0\.0\.0\.0|\[::1\]|[\w-]+\.(localhost|test))(?=[:/]|$)|^:\d+",
    re.I,
)

# Options in front of the verb that take a value: aws --profile prod s3 ...
OPTIONS_WITH_VALUE = {
    "aws": "--profile --region --output --endpoint-url --color --query",
    "az": "--subscription -o --output",
    "bq": "--project_id --dataset_id --location",
    "docker": "--context -c -H --host -l --log-level --config",
    "docker-compose": "-f --file -p --project-name --env-file --profile",
    "firebase": "--project -P",
    "fly": "-a --app",
    "gcloud": "--project --account --configuration --format",
    "gh": "-R --repo",
    "gsutil": "-o -h -u",
    "helm": "-n --namespace --kube-context --kubeconfig",
    "heroku": "",
    "kubectl": "-n --namespace --context --kubeconfig --cluster --user -s --server",
    "oc": "-n --namespace --context --kubeconfig",
    "podman": "--connection -c --url",
    "pulumi": "-C --cwd --color",
    "railway": "",
    "supabase": "--workdir",
    "terraform": "",
    "terragrunt": "--terragrunt-working-dir",
    "tofu": "",
    "vercel": "--cwd --token -t --scope",
    "wrangler": "-c --config",
}


@dataclass
class Call:
    """One command, sorted: `docker volume rm -f data` has the words volume, rm, data and the flag -f."""

    name: str
    args: list[str]

    def __post_init__(self):
        self.flags = [a for a in self.args if a.startswith("-")]
        self.words = [a for a in self.args if not a.startswith("-")]
        self.low = [w.lower() for w in self.words[:6]]
        self.first, self.second = (self.low + ["", ""])[:2]
        self.all_flags = " ".join(self.flags)
        self.text = " ".join(self.args)
        end = next((k for k, a in enumerate(self.args) if a.startswith("-")), len(self.args))
        self.before_flags = [a.lower() for a in self.args[:end]]

    def has(self, *flags: str) -> bool:
        return bool(set(flags) & set(self.flags))

    def values(self, names: str) -> list[str]:
        """Values of options whose name ends like this: --db-instance-identifier prod"""
        apart = [
            self.args[k + 1]
            for k, a in enumerate(self.args[:-1])
            if re.fullmatch(rf"--?([\w-]*-)?({names})", a) and not self.args[k + 1].startswith("-")
        ]
        joined = [m[1] for a in self.args if (m := re.fullmatch(rf"--(?:[\w-]*-)?(?:{names})=(.+)", a))]
        return apart[:3] + joined[:3]


TOOLS = {}


def tool(*names: str):
    def add(function):
        TOOLS.update(dict.fromkeys(names, function))
        return function

    return add


def look_at(look, name: str, args: list[str]) -> None:
    """Note in `look` what this command would destroy."""
    while args and args[0].startswith("-") and name in OPTIONS_WITH_VALUE:
        args = args[2:] if args[0] in OPTIONS_WITH_VALUE[name].split() else args[1:]
    call = Call(name, args)
    if name in TOOLS:
        TOOLS[name](look, call)
    elif re.match(r"mkfs|mke2fs$|newfs", name):
        look.add(DISK, names=call.words[-1:])
    elif name.startswith("kafka-topics") and call.has("--delete"):
        gone_for_good(look, call)
    elif re.match(r"remove-(az|ad[a-z]|s3|ec2|rds|ddb|gc|vm|sql|mg|cf|volume|website|localuser)", name):  # PowerShell
        look.add(CLOUD, names=call.words[:1])
    elif name.startswith(UNKNOWN) and any(re.match(r"-\w*r\w*f|-\w*f\w*r", f) for f in call.flags):  # $X -rf ~/work
        look.remove("rm", args, Command())


def gone_for_good(look, call: Call) -> None:
    look.add("deletes something that can't be made again", names=call.words[1:3])


# ---- servers and the cloud ----


@tool("terraform", "tofu", "terragrunt", "tf", "cdktf")
def terraform(look, call: Call) -> None:
    starts = call.first in ("destroy", "destroy-all", "run-all", "run", "stack", "all")
    destroys = starts and {"destroy", "destroy-all"} & set(call.low[:2])
    applies = "apply" in call.low and call.has("-destroy", "--destroy")
    if (destroys or applies) and not call.has("-help"):
        elsewhere = (look.locate(f.partition("=")[2])[0] for f in call.flags if f.startswith("-chdir="))
        look.add(CLOUD, names=look.resources(next(elsewhere, look.now)))


@tool("pulumi", "cdk", "sst", "serverless", "sls", "eksctl", "copilot", "sam", "cdk8s", "ecs-cli", "kops")
def deployed_stack(look, call: Call) -> None:
    removes = call.first in ("destroy", "remove", "delete") or call.second == "delete"
    if removes or (call.first, call.second) == ("stack", "rm"):
        look.add(CLOUD, names=call.words[1:3])


@tool("kubectl", "oc", "k", "k3s")
def kubernetes(look, call: Call) -> None:
    if "delete" not in call.low:
        return
    verb = call.low.index("delete")
    kind = call.low[verb + 1 : verb + 2]
    # Kubernetes starts these again by itself
    comes_back = kind and re.match(r"(pods?|po|jobs?|events?|replicasets?|rs)(/|$)", kind[0]) and not call.has("--all")
    if not comes_back:
        look.add(CLOUD, names=[" ".join(call.words[verb + 1 : verb + 3])])


@tool("helm")
def helm(look, call: Call) -> None:
    if call.first in ("uninstall", "delete", "del", "un"):
        look.add(CLOUD, names=call.words[1:3])


@tool("docker", "podman", "nerdctl", "docker-compose", "podman-compose")
def containers(look, call: Call) -> None:
    low = ["compose", *call.low] if call.name.endswith("-compose") else call.low
    with_volumes = any(re.fullmatch(r"-\w*v\w*|--volumes", f) for f in call.flags)
    if low[:1] == ["volume"] and low[1:2] and low[1] in ("rm", "remove", "prune"):
        look.add(CLOUD, names=call.words[2:5])
    elif low[:2] == ["system", "prune"] and call.has("--volumes"):
        look.add(CLOUD, names=["every unused volume"])
    elif low[:1] == ["compose"] and with_volumes and ("down" in low or "rm" in low):
        look.add(CLOUD, names=["the volumes of this project"])


@tool("aws")
def aws(look, call: Call) -> None:
    verb = call.second
    if call.first == "s3":
        removes = (
            verb == "rb" or (verb == "rm" and call.has("--recursive")) or (verb == "sync" and call.has("--delete"))
        )
    else:
        removes = re.match(
            r"(delete|terminate|purge|destroy)-(?!message|object-tagging|tags)|schedule-key-deletion|batch-delete", verb
        )
    if removes:
        buckets = [w for w in call.words[2:] if w.startswith("s3://")]
        look.add(CLOUD, names=buckets[-1:] or call.values("identifier|name|ids?|bucket|arn"))


CLOUD_VERBS = re.compile(
    r"(batch-)?(delete|purge|destroy|delete-batch|list|read|show|describe|get\S*|create|update|query|logs?)"
)


@tool("gcloud", "az", "gsutil", "bq", "oci", "ibmcloud")
def other_clouds(look, call: Call) -> None:
    low, name = call.low, call.name
    recursive = any(re.fullmatch(r"-\w*[rR]\w*|--recursive", f) for f in call.flags)
    verb = next((w for w in call.before_flags if CLOUD_VERBS.fullmatch(w)), "")
    removes = (
        re.search(r"delete|purge|destroy", verb)
        or (low[:2] == ["storage", "rm"] and recursive)
        or (name == "bq" and "rm" in low)
        or (
            name in ("gsutil", "bq")
            and ("rb" in low or ("rm" in low and recursive) or ("rsync" in low and call.has("-d")))
        )
    )
    if removes:
        look.add(CLOUD, names=[w for w in call.words if "://" in w] or call.words[-1:])
    elif name == "bq" and (found := sql(" ".join(call.words[1:]))):
        look.add(DATABASE, names=found)


# fmt: off
@tool("railway", "fly", "flyctl", "heroku", "vercel", "netlify", "render", "neonctl", "neon", "supabase", "firebase", "wrangler",
      "doctl", "pscale", "turso", "hcloud", "linode-cli", "vultr-cli", "scw", "upstash", "convex", "planetscale")
# fmt: on
def hosting(look, call: Call) -> None:
    harmless = call.first in ("deploy", "logs", "log", "env", "secrets", "domains", "certs") or call.has("--local")
    removes = re.search(
        r"(^| |:)(delete|destroy|remove|rm|down|destroy-all|pg:reset)( |$)", " ".join(call.before_flags[:4])
    )
    if (removes and not harmless) or call.low[:2] == ["db", "reset"]:
        look.add(CLOUD, names=call.words[-1:])
        return
    with_spaces = [a.partition("=")[2] if re.match(r"--\w+=", a) else a for a in call.args if re.search(r"\s", a)]
    if found := sql(" ".join(with_spaces)):  # heroku pg:psql -c "DROP TABLE users"
        look.add(DATABASE, names=found)


@tool("gh")
def github(look, call: Call) -> None:
    deletes = call.first in ("repo", "release", "project", "codespace") and call.second == "delete"
    by_api = call.first == "api" and ("DELETE" in [m.upper() for m in call.values("method|X")] or call.has("-XDELETE"))
    if deletes or by_api:
        look.add(SERVICE, names=call.words[2:3] or call.words[1:2])


@tool("curl", "http", "https", "xh", "httpie", "wget", "invoke-restmethod", "invoke-webrequest", "irm", "iwr")
def web_request(look, call: Call) -> None:
    words, text = call.words, call.text
    url = next((w for w in words if "://" in w or LOCAL.match(w)), words[-1] if words else "")
    things = "volume|database|project|service|bucket|instance|environment"
    titled = "Volume|Database|Project|Service|Bucket|Instance|Environment"
    deletes = (
        re.search(r"(^| )(-\w*X ?|--request[ =]|-Method |--method[ =])[\"']?DELETE\b", text, re.I)
        or (call.name in ("http", "https", "xh", "httpie") and "DELETE" in words)
        or re.search(rf"\b\w*({things})(Delete|Destroy)\b|\bdelete({titled})\b", text)  # GraphQL
    )
    if deletes and not LOCAL.match(url) and not url.startswith(UNKNOWN):
        look.add(SERVICE, names=[url])


@tool("npm")
def npm(look, call: Call) -> None:
    if call.first == "unpublish":
        look.add(SERVICE, names=call.words[1:2])


# ---- disks and files ----


def erases_disk(call: Call) -> bool:
    name, first = call.name, call.first
    always = ("diskpart", "clear-disk", "format-volume", "initialize-disk", "remove-partition", "blkdiscard")
    if name in always or name in ("lvremove", "vgremove", "pvremove"):
        return True
    checks = {
        "wipefs": lambda: re.search(r"-\w*a|--all", call.all_flags),
        "format": lambda: re.match(r"[a-z]:", first),
        "diskutil": lambda: re.match(r"erase|zero|secureerase|partitiondisk", first),
        "zfs": lambda: first == "destroy",
        "zpool": lambda: first == "destroy",
        "sgdisk": lambda: re.search(r"-Z|--zap", call.all_flags),
        "cryptsetup": lambda: first in ("luksformat", "erase", "lukserase"),
    }
    return name in checks and bool(checks[name]())


# fmt: off
@tool("diskpart", "clear-disk", "format-volume", "initialize-disk", "remove-partition", "blkdiscard", "lvremove", "vgremove", "pvremove",
      "wipefs", "format", "diskutil", "zfs", "zpool", "sgdisk", "cryptsetup")
# fmt: on
def disk(look, call: Call) -> None:
    if erases_disk(call):
        look.add(DISK, names=call.words[-1:])


@tool("dd")
def dd(look, call: Call) -> None:
    if re.search(r"\bof=/dev/(?!null|zero|stdout|stderr|fd|tty)", call.text):
        look.add(DISK, names=call.words[-1:])
    elif to := re.search(r"\bof=(\S+)", call.text):
        look.overwrite(to[1], ">", True)


@tool("tee")
def tee(look, call: Call) -> None:
    if any(re.match(r"/dev/([shv]d|nvme|disk)", w) for w in call.words):
        look.add(DISK, names=call.words[-1:])
    elif not call.has("-a", "--append"):
        for file in call.words:
            look.overwrite(file, ">", True)


@tool("truncate", "clear-content", "clc")
def empty(look, call: Call) -> None:
    for file in call.words:
        is_size = re.fullmatch(r"[+-]?\d+\w?", file)
        if not is_size and not look.stays(file):
            look.add("empties a file outside the project", [look.locate(file)[0]])


@tool("mv", "move-item", "move", "cp", "copy-item")
def move(look, call: Call) -> None:
    if call.name == "mv" and call.words[-1:] == ["/dev/null"]:
        look.remove("rm", ["-r", *call.words[:-1]], Command())
    elif call.name == "cp" and call.first == "/dev/null":
        look.add("empties a file", [look.locate(call.words[-1])[0]])


@tool("rsync")
def rsync(look, call: Call) -> None:
    deletes = any(f.startswith("--del") for f in call.flags)
    only_shows = any(re.fullmatch(r"-\w*n\w*", f) for f in call.flags)
    if not deletes or only_shows or not call.words:
        return
    to = call.words[-1]
    if re.match(r"[\w.@-]{2,}:", to) or not look.stays(to):
        on_this_disk = ":" not in to[2:]  # C:\ is no server
        look.add(OUTSIDE, [look.locate(to)[0]] if on_this_disk else [], [to])


@tool("robocopy")
def robocopy(look, call: Call) -> None:
    mirrors = any(a.lower() in ("/mir", "/purge") for a in call.args)
    if mirrors and len(call.words) > 1 and not look.stays(call.words[1]):
        look.add(OUTSIDE, [look.locate(call.words[1])[0]])


@tool("rclone")
def rclone(look, call: Call) -> None:
    if call.first in ("purge", "delete", "sync") and not call.has("-n"):
        look.add(CLOUD, names=call.words[-1:])


# ---- databases ----


@tool("dropdb", "dropuser", "mysqladmin", "mongorestore", "pg_restore")
def database_tool(look, call: Call) -> None:
    drops = {
        "mysqladmin": "drop" in call.low,
        "mongorestore": call.has("--drop"),
        "pg_restore": call.has("-c", "--clean"),
    }
    if drops.get(call.name, True):
        look.add(DATABASE, names=call.words[-1:])


RESETS = re.compile(
    r"^migrate reset|\bdb:(drop|reset|purge|wipe|nuke|schema:load)|^(flush|reset_db|sqlflush)\b|^push --force"
    r"|migrate:(fresh|reset|refresh)|schema:drop|^(db )?downgrade base|^db (reset|drop|clean)|^ecto\.(drop|reset)|rollback --all"
)


# fmt: off
@tool("prisma", "drizzle-kit", "rails", "rake", "manage.py", "artisan", "sequelize", "sequelize-cli", "typeorm", "knex", "alembic", "wp",
      "django-admin", "doctrine", "flask", "mix")
# fmt: on
def framework(look, call: Call) -> None:
    for_tests = "test" in (look.env.get(v, [""])[0] for v in ("RAILS_ENV", "NODE_ENV", "APP_ENV"))
    if for_tests or call.has("--env=testing"):
        return
    if RESETS.search(" ".join(call.low) + " " + call.all_flags) or call.has("--force-reset", "--accept-data-loss"):
        look.add(DATABASE)


@tool("dotnet")
def dotnet(look, call: Call) -> None:
    if call.low[:3] == ["ef", "database", "drop"]:
        look.add(DATABASE)


@tool("invoke-sqlcmd")
def sqlcmd(look, call: Call) -> None:
    if found := sql(";".join(a for a in call.args if re.search(r"\s", a))):
        look.add(DATABASE, names=found)


# ---- backups, keys and the rest ----


# fmt: off
@tool("crontab", "vault", "vssadmin", "wbadmin", "tmutil", "restic", "borg", "velero", "etcdctl", "userdel", "gpg", "reg", "virsh",
      "vagrant", "multipass")
# fmt: on
def hard_to_make_again(look, call: Call) -> None:
    name, first = call.name, call.first
    removes = {
        "crontab": call.has("-r"),
        "vault": first == "destroy" or re.search(r"(kv (destroy|metadata delete)|secrets disable)", " ".join(call.low)),
        "restic": "delete" in call.low[:2] or call.has("--prune"),
        "etcdctl": first == "del",
        "userdel": re.search(r"-\w*r", call.all_flags),
        "gpg": any(f.startswith("--delete-secret") for f in call.flags),
        "reg": first == "delete",
        "virsh": first == "undefine",
        "vagrant": first == "destroy",
        "multipass": first == "purge",
    }
    if name in ("vssadmin", "wbadmin", "tmutil"):
        gone = first.startswith("delete")
    elif name in ("borg", "velero"):
        gone = "delete" in call.low[:2]
    else:
        gone = removes[name]
    if gone:
        gone_for_good(look, call)
