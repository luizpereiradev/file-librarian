/* Prints its pid, its responsible pid and its own image. */
#include <mach-o/dyld.h>
#include <stdio.h>
#include <unistd.h>
extern pid_t responsibility_get_pid_responsible_for_pid(pid_t);
int main(void) {
    char path[1024];
    uint32_t size = sizeof path;
    _NSGetExecutablePath(path, &size);
    pid_t me = getpid();
    printf("who: pid=%d responsible=%d image=%s\n", me,
           responsibility_get_pid_responsible_for_pid(me), path);
    return 0;
}
