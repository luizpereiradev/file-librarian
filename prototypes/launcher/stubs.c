/*
 * stub PROGRAM [ARG...]
 * Built with -DEXEC: replaces itself with PROGRAM. Otherwise: posix_spawns
 * PROGRAM and waits for it. Either way PROGRAM gets its arguments as given and
 * an empty environment (no variable at all, so no PATH: name it by full path).
 */
#include <spawn.h>
#include <stdio.h>
#include <sys/wait.h>
#include <unistd.h>
extern pid_t responsibility_get_pid_responsible_for_pid(pid_t);
int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: %s PROGRAM [ARG...]\n", argv[0]);
        return 64;
    }
    printf("stub: pid=%d responsible=%d\n", getpid(),
           responsibility_get_pid_responsible_for_pid(getpid()));
    fflush(stdout);
    char *env[] = {NULL};
#ifdef EXEC
    execve(argv[1], argv + 1, env);
    perror("exec");
    return 1;
#else
    pid_t pid;
    if (posix_spawn(&pid, argv[1], NULL, NULL, argv + 1, env) != 0) return 1;
    int status;
    waitpid(pid, &status, 0);
    return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
#endif
}
