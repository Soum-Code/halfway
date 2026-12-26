# Halfway

**What happens to your data if an AI agent's tool dies halfway through, and the agent simply tries again?**

Halfway finds out. It runs an [MCP](https://modelcontextprotocol.io) server, kills it at each system call that
changes something, restarts it, repeats the same call, and compares the files on disk with a run that was never
interrupted. With `--power` it also cuts the power. No language model is involved: the verdict comes from the data.

MCP lets a tool declare itself safe to repeat (`idempotentHint`), and a client may retry on the strength of that.
Halfway looks for a case where it is not.

## A real example

`filesystem-mcp` 2.0.0 (npm), tool `insert`, adding the line `x` to a file that contains `one`:

| | the file afterwards | what the agent is told |
|---|---|---|
| no crash | `one`, `x` | success |
| killed halfway, then retried | `x` | **success** |

The tool empties the file before writing the new text. The original text is gone, and nothing reports it.

## Reading a memory can erase all of them

`toon-memory` 4.5.0 (npm), unmodified, in a virtual machine with an XFS disk. I asked it to look up a memory. It answered correctly, and then the machine lost its power:

| `data.toon`, which holds every memory | size |
|---|---|
| before the call | 304 bytes |
| after the correct answer | 352 bytes |
| after the power cut | **0 bytes** |

The server counts how often each memory is read, so it writes everything to a new file and renames that over the old one.
This is the usual way to save safely, and it does survive a crash. But the new content was never flushed to the disk with
`fsync`, and the rename got there first. On ext4 with default settings the file survived. More under [power cuts](#power-cuts).

## Try it

You need Docker. Everything runs in a container without network access.

```sh
docker build -t halfway .
sh run.sh python -m halfway examples/planted.json
```

```
SAFE         planted/atomic_order  (declared safe to repeat; 4/4 points; 2.0s)
TORN         planted/two_file_order  (declared safe to repeat; 7/7 points; 2.1s)
    killed before: openat stock.json.new   replay with: --tool two_file_order --point 3
    --- ran once
    +++ after crash and retry
    @@ -9 +8,0 @@
    -work/stock.json: 9
```

### Test your own server

Halfway reads each tool's input schema, creates a few older records, finds inputs that work, and starts crashing.
It calls **every** tool with made-up input, including those that delete, so use the container. It has no network,
and sees your server's folder read-only:

```sh
SERVER=/path/to/your-server sh run.sh python -m halfway --yes -- node /server/dist/index.js
```

Node and Python are in the image. If your server needs more, build an image `FROM halfway`, as `pilot/Dockerfile` does.
Tools that Halfway finds no working input for are listed as not tested, with the server's last answer.

Without the container, only the working, home and temporary folders are replaced. Anything else your server can
reach, such as a database, a file beside its code or an online account, is **changed for real**. This needs Linux and
`strace`, and most systems only let it watch other programs after
`sudo setcap cap_sys_ptrace+ep "$(command -v strace)"`, which gives every user of the machine that right.

`pip install git+https://github.com/Soum-Code/halfway` gives you the same thing as a command, `halfway`, for Linux.

Environment variables are not passed on unless you ask for them with `--env NAME`. To choose the inputs yourself,
describe the server in a file like `examples/planted.json`: the command, and for each tool some arguments and, if
needed, `setup` calls. `{work}` stands for the server's working folder.

### In GitHub Actions

```yaml
- uses: actions/checkout@v7
- run: npm ci && npm run build
- uses: Soum-Code/halfway@main
  with:
    command: node dist/index.js
```

Add `options: --power` to cut the power as well.

Use it only where the server cannot reach anything that matters: here it does have a network.

The exit code is 1 if older data is lost, or if a tool with `idempotentHint` turns out not to be safe to repeat. It is
2 if nothing could be tested, or if an input you wrote yourself could not be. Otherwise it is 0.

## Verdicts

| verdict | after the crash and the retry |
|---|---|
| safe | same data as one clean run |
| litter | right data, plus leftover files |
| blocked | refused at first, right once a leftover lock is an hour old |
| duplicated | the work was done twice |
| torn | the data differs in some other way, if only by an extra log line |
| stuck | the retry fails, or never answers |
| cannot tell | clean runs disagree, or some crash points could not be tested |

A tool passes only if **every** crash point was tested. Otherwise the answer is "cannot tell".

A tool that changes files outside the test folder also gets "cannot tell", because nothing compares those.

Separately, Halfway reports when **older data is lost**: records that existed before the call, and that neither
undisturbed calls nor restarts touch, are missing after the crash and the retry.

## Results on real servers

There are two sets of results: a **pilot** on 30 servers with inputs I wrote by hand, and a **study** that tried every
eligible server with inputs that Halfway worked out by itself.

### Pilot: inputs written by hand

68 tools on 30 servers were crash-tested, at 929 crash points.

| | tools | servers |
|---|---|---|
| declared safe to repeat | 19 | 7 |
| of these, **broke that promise** | **5** | **3** |
| made no promise | 49 | 26 |
| of these, **lost data or got stuck** | **11** | **6** |

| server | tool | what goes wrong |
|---|---|---|
| `toon-memory` 4.5.0 | `memory_checkpoint` * | saves another checkpoint on every repeat, although it is documented to update one. Needs no crash |
| `hippo-memory` 3.31.0 | `hippo_learn` * | the markdown copy of the lesson is never written. The database is right, and the code treats the copy as best effort |
| `crbro-memory` 2.12.2 | `crbro_context` *, `crbro_map` *, `crbro_consolidate` *, `crbro_learn` | a leftover guard file blocks later calls until maintenance runs. The author chose this and says so in the code. `crbro_consolidate` also adds its summary twice |
| `filesystem-mcp` 2.0.0 | `insert`, `str_replace` | the user's text is lost |
| `project-knowledge-mcp` 1.0.6 | `register_project`, `register_feature`, `remove_feature` | earlier entries are lost |
| `tan-memory` 0.4.2 | `reminder_write` | earlier reminders are lost |
| `@j0hanz/filesystem-mcp` 2.23.0 | `move`, `create` | the moved file is left under a hidden name; the second of two files is never created |
| `memory-vault` 0.5.0 | `create`, `rename` | the index does not match the notes until the next successful change |

\* declared safe to repeat. These 16 tools come down to 10 separate causes.

Reported to the maintainers in December 2026:
[filesystem-mcp](https://github.com/domdomegg/filesystem-mcp/issues/54) (with a [fix](https://github.com/domdomegg/filesystem-mcp/pull/55)),
[project-knowledge-mcp](https://github.com/punic-pillars/project-knowledge-mcp/issues/15),
[tan-memory](https://github.com/heenljy/tan-memory/issues/1) (**fixed by its author in 0.5.2**),
[toon-memory](https://github.com/LuiggiVal08/toon-memory/issues/4),
[crbro-memory](https://github.com/Octonove/crbro-memory/issues/7) and
[@j0hanz/filesystem-mcp](https://github.com/j0hanz/filesystem-mcp/issues/324).
Not reported: `hippo-memory`, where only a best-effort copy is affected, and `memory-vault`, which has no public issue tracker.

The official `@modelcontextprotocol/server-memory` 2.2.4 kept its promise: a crash can block it for a while, but the data
always ended up right.

**Simpler checks.** Only dropping the reply and retrying flags 6 of the 16. Calling the tool twice flags 14, but it
also flags 26 other tools, most of which just create a new record each time, and it cannot tell that from lost data.
Among the 5 broken promises it misses 2.

**False alarms.** Halfway flagged 43 tools. After checking by hand, 16 were real, 17 simply repeat their work and never
claimed otherwise, 7 were false alarms (only a log or a search index differed) and 3 are still unclear.

Every failure in this table was replayed five times with the same result each time, then checked by hand. For
most of them I also found the cause in the server's source. Details are in `pilot/checked.json`, raw results in `pilot/results.jsonl`.

### Study: every eligible server, no inputs written by hand

| | servers | tools |
|---|---|---|
| npm packages in the registry sample | 290 | |
| installed and started | 234 | 3,669 |
| **crash-tested**, at 2,255 crash points | **44** | **154** |

Most of the 3,669 tools never got that far: 2,248 changed nothing on disk with the input Halfway found, and for 1,256 it
found no input that works. About half of those answered with something about an account, a key or the network, going
by keywords. So this is a study of 44 servers, 17 of which were not in the pilot, and not of 290.

| what Halfway flagged | tools | after checking by hand |
|---|---|---|
| older data is lost | 10 | 9 real, on 4 servers. 1 false alarm: a counter that had changed |
| `idempotentHint` tool duplicated, torn or stuck | 7 of 16 | 7 real, on 3 servers |
| `readOnlyHint` tool that differs after the retry | 8 | only logs and use counts, so not faults |

In 6 of the 9 losses, the retry reported success. Two of the servers with faults were not in the pilot:

- `suprasuta-markdown-mcp` 0.1.4, `convert_to_markdown` and `convert_folder_to_markdown`, both with `idempotentHint`: a crash
  leaves an empty output file, and the retry writes the text to a second one beside it ([reported](https://github.com/Narashiman-K/Markdown-Notes-MCP/issues/1)).
- A memory server whose saved memories can all be lost. I found no public place to report it, so it is withheld here and
  in the data.

**How much it misses.** The pilot gives a yardstick: of its 16 confirmed failures, the study flagged 12 without any help.
It found no input for one, a call without effect for another, and saw only leftover files for two. The input finder was
improved while looking at the pilot's tools, so expect it to do worse on others.

**It was run twice.** The rules in `study/run.py` were published before the first full run. That run found 7 of the 16, and a
review by a separate AI agent then showed two ways to get a wrong verdict. I fixed those, improved the input finder and ran
everything again under the same rules. Five servers were run once more because Halfway had mistaken a file of its own
for a change by the server. Both runs are in `study/`; every tool in the table above was then replayed five times.

### Power cuts

A killed process leaves everything it wrote in the system's cache. A power cut, or a crash of the whole machine, also
loses what was never flushed. So I ran the study's tools again with `--power`: 155 tools on 44 servers, in 423 states
that only a power cut leaves behind.

| | tools | servers |
|---|---|---|
| lost older data in a power cut | 40 | 15 |
| of these, lost nothing when killed | 30 | 12 |
| **of these, lost records or notes of the user**, after checking by hand | **14** | **7** |

The other 16 lost only a counter, a search index, the server's own state or files it generates from a database,
or, for one, nothing but a backup copy on a real machine.

I then ran those 14 tools without Halfway: the real server, in a virtual machine, until it had replied, and then I cut the
power. On XFS the file was empty **in all 14 cases**. On ext4 with default settings it was intact in all 14.
Most of these servers save by writing a new file and renaming it, and two say in a comment that this makes it safe.

I ran everything twice, because the first run took any message of the server for its reply. Both runs flagged the same 40
tools.
A later run, after a review had led to fixes in Halfway, flagged 39 of them and no others. The last one lists its notes in a
random order, so its undisturbed runs often differ and it cannot be judged; on the third repeat it gave the same result.

| server | tools | what is lost | |
|---|---|---|---|
| `toon-memory` 4.5.0 | `memory_recall`, `memory_search` and 4 more | every memory | [reported](https://github.com/LuiggiVal08/toon-memory/issues/5) |
| `neurodivergent-memory` 0.1.8, and 0.3.9 | `update_memory`, `delete_memory`, and in 0.1.8 `retrieve_memory` | every memory | [reported](https://github.com/jmeyer1980/neurodivergent-memory/issues/199) |
| `tan-memory` 0.4.2 | `memory_retag` | every memory | **not in 0.5.2** |
| `thron-memory` 0.2.1 | `remember` | all facts not yet filed | [reported](https://github.com/jacobbarglof/thron-memory/issues/1) |
| `crbro-memory` 2.12.2 | `crbro_learn` | the facts of one project | [reported](https://github.com/Octonove/crbro-memory/issues/8) |

The other two servers have no public issue tracker, so they are not named, here or in the data.

`tan-memory` shows that this can be fixed. Its author answered the report about crashes by writing to a new file, flushing it
and only then renaming it, also in the other places that overwrite a file. I tested that version too: 10 tools with kills, the same 10 with modelled power cuts,
and 2 with real ones. No older record was lost.

**On which machines?** That depends on the file system. The model assumes what POSIX allows: names reach the disk first,
and data only when it is flushed. I checked that with real power cuts in a virtual machine (Linux 6.12), five
for each cell, always with the same outcome. Each file held `old`; `new` was then written without an error:

| | written to a new file, renamed over the old one | the same, but flushed first | a new file | emptied and rewritten |
|---|---|---|---|---|
| XFS | **empty** | new | **empty** | new |
| ext4 | new | new | **empty** | new |
| ext4, `noauto_da_alloc` | **empty** | new | **empty** | **empty** |
| Btrfs | old | new | absent | old |

Another program flushed a file of its own just before the cut, as happens all the time. When nothing did and the power
went after 8 seconds, XFS and Btrfs more often still had the old state. Everything is in `powertest/`.

So replacing a file by a rename without a flush kept its content on ext4 and Btrfs, which most Linux desktops use, and lost
it on XFS, the default of Red Hat Enterprise Linux. A file that did not exist before can come back empty on ext4 as well. Halfway reports both cases. I tested neither macOS nor Windows.

**The fix** is one line, `fsync` on the new file before the rename. A database such as SQLite already does it.

### How the servers were chosen

Sixteen search terms, fixed in advance, matched 1,399 servers in the official MCP registry. Of these, 290 were npm
packages that run locally and need no settings. The study tried all of them. For the pilot I chose 57 from their
descriptions, at most two per publisher, before testing any of them. 42 of the 57 started.

### What this does not show

- It is **not** an estimate for all MCP servers: the sample is small, npm only, and leans towards note and memory tools.
- Each tool was tried with one or two inputs. Other inputs may behave differently.
- Without `--power` the process is killed, not the machine.
- With it, names are taken to reach the disk at once and in order. In reality a rename that was not followed by a flush of
  its folder can be undone as well, so "nothing forgotten" is too kind. Data that is only partly written is not tried.
- Many of these windows last well under a millisecond. Halfway shows what can happen, not how often.
- Changes made through memory-mapped files or `io_uring` are not seen as crash points.
- Only local files are compared. Effects on remote services are not seen.
- Tools with more than 40 crash points were sampled, so they can fail here but never pass.
- Values that differ between clean runs, such as IDs and times, are ignored. A bug that only affects such a value is missed.

## How it works

1. Build a starting state, then run the call cleanly three times. Words that differ between those runs (IDs, hashes,
   process numbers) are ignored from then on.
2. Watch the call with `strace` to list every system call that changes a file, plus the reply itself. Each is a crash point.
3. For each point, start from a fresh copy, attach `strace` and have it send `SIGKILL` as that call begins. The run
   counts only if the log proves that this exact call was cut off.
4. Restart the server, repeat the call and compare, also with undisturbed runs that start the server as often. If the retry is refused, make the files an hour older and try
   once more, to tell a lock that expires from one that never does.

With `--power`, step 2 also records the data of every write. A small model replays it and keeps track of what has been
flushed. If the model does not end with exactly the files that are really there, the answer is "cannot tell". Otherwise the
server is restarted on each state that a power cut could have left, and judged in the same way. If older data was lost on
any file system, the exit code is 1.

## Tests

```sh
sh test.sh
```

The suite runs Halfway on a server with 24 tools whose correct verdicts are known in advance. They include cases that
Halfway itself once got wrong: a kill that missed its target, a fault hidden in a second thread, a server that stores its
data elsewhere, and one that tidies up whenever it starts.

## Repeating the results

```sh
docker build -t halfway-pilot -f pilot/Dockerfile .
IMAGE=halfway-pilot sh run.sh python -m pilot.run pilot/commands.jsonl --max-points 40 --only filesystem-mcp/insert
python pilot/report.py pilot/results.jsonl
```

Leave out `--only` to run all of it, which takes about five minutes on a laptop when split three ways with `--shard`.
The study needs about 15 GB of disk and half an hour:

```sh
docker build -t halfway-study --build-arg LIST=study/install.txt -f pilot/Dockerfile .
IMAGE=halfway-study sh run.sh python pilot/list.py > commands.jsonl
IMAGE=halfway-study MEM=4g sh run.sh python -m study.run commands.jsonl --jobs 6 > results.jsonl
python study/report.py study/results.jsonl study/checked.json
IMAGE=halfway-study MEM=4g sh run.sh python -m study.run commands.jsonl --power --jobs 6 > power.jsonl
python study/report_power.py study/power.jsonl study/checked_power.json
```

The power cuts in the virtual machine need neither special hardware nor extra rights; see the top of `powertest/run.py`
and `powertest/server.py`.

Package versions are pinned in `pilot/install.txt` and `study/install.txt`, but not the versions of their own dependencies.

I repeated the whole pilot twice: once on a freshly built image (76 of 78 verdicts the same) and once after the changes
that followed the review (72 of 78). All 16 failures in the table came out the same both times. Most of the others moved
to or from "cannot tell".

## Related work

Crash-point testing is an old idea in file systems and databases. Halfway applies it to MCP tools and to the promise
they make about retries. As of December 2026, the closest work I found:

- [Checking Retry Transparency in Agent Tools](https://arxiv.org/abs/2611.23307) checks retry safety of agent tools
  against contracts written by hand. Halfway needs no contract: one clean run is the reference.
- [Promptly Crashed](https://arxiv.org/abs/2612.18011) also uses `strace` to explore crash points, including power loss,
  but tests what coding agents such as Claude Code do to files, not MCP servers or their retry hints.
- [oncecall](https://github.com/JASHD12/oncecall) audits MCP servers for repeated effects after a lost reply. It does not
  kill the server partway through a call. In this pilot, a lost reply alone revealed 6 of the 16 failures.

## Licence

MIT, see `LICENSE`.
