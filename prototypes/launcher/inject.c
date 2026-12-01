#include <stdio.h>
__attribute__((constructor)) static void hello(void) { fprintf(stderr, "INJECTED via DYLD_INSERT_LIBRARIES\n"); }
