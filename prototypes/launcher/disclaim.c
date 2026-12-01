/* Starts argv[1..] as its own responsible process, as launchd does for an agent. */
#include <spawn.h>
#include <stdio.h>
#include <sys/wait.h>
extern int responsibility_spawnattrs_setdisclaim(posix_spawnattr_t *, int);
extern char **environ;
int main(int argc, char **argv) {
    posix_spawnattr_t attr;
    posix_spawnattr_init(&attr);
    if (responsibility_spawnattrs_setdisclaim(&attr, 1) != 0) { perror("disclaim"); return 1; }
    pid_t pid;
    int rc = posix_spawn(&pid, argv[1], NULL, &attr, argv + 1, environ);
    if (rc != 0) { printf("spawn failed: %d\n", rc); return 1; }
    int status;
    waitpid(pid, &status, 0);
    printf("disclaim: started pid=%d\n", pid);
    return 0;
}
