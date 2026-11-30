/* EXEC: replaces itself with argv[1]. Otherwise posix_spawns argv[1] and waits. */
#include <spawn.h>
#include <stdio.h>
#include <sys/wait.h>
#include <unistd.h>
extern pid_t responsibility_get_pid_responsible_for_pid(pid_t);
int main(int argc, char **argv) {
    (void)argc;
    printf("stub: pid=%d responsible=%d\n", getpid(),
           responsibility_get_pid_responsible_for_pid(getpid()));
    fflush(stdout);
    char *args[] = {argv[1], NULL};
    char *env[] = {NULL};
#ifdef EXEC
    execve(argv[1], args, env);
    perror("exec");
    return 1;
#else
    pid_t pid;
    if (posix_spawn(&pid, argv[1], NULL, NULL, args, env) != 0) return 1;
    int status;
    waitpid(pid, &status, 0);
    return 0;
#endif
}
