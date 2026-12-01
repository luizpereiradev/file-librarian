# A launcher that runs only flib (not shipped)

The evidence behind [ADR 0006](../../docs/decisions/0006-full-disk-access-launcher.md).
`./measure.sh` builds everything in a throwaway folder and prints what each
piece shows; it installs no LaunchAgent, changes no privacy setting and signs
only the files it built.

| File | What it shows |
| --- | --- |
| `who.c` | its pid, the pid macOS holds responsible for it, and its own image |
| `disclaim.c` | any program can start another as its own responsible process, as launchd does for an agent (`responsibility_spawnattrs_setdisclaim`) |
| `stubs.c` | `stub PROGRAM [ARG...]`: an `exec` stub keeps its pid and responsible pid but becomes the program it runs; a `posix_spawn` stub stays the responsible process of its child. The program gets the arguments given and an empty environment |
| `launcher.c` | Python embedded with an isolated configuration, `-m file_librarian` fixed, and only the words the agents use accepted |
| `inject.c` | a library that announces itself when `DYLD_INSERT_LIBRARIES` loads it |

When the default `cc` cannot link (a Command Line Tools SDK newer than the
selected Xcode's linker), pass a compiler and SDK that match:
`CC="/Library/Developer/CommandLineTools/usr/bin/cc -isysroot /Library/Developer/CommandLineTools/SDKs/MacOSX.sdk" ./measure.sh`.

`KEEP=<new folder> ./measure.sh` builds into that folder and keeps it, for
the manual checks.

None of this checks a real Full Disk Access grant: that needs System Settings.
The ADR lists the steps that would.
