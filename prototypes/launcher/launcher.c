/*
 * A launcher that embeds Python and can only run `python -I -m file_librarian
 * <allowed words>`. It must sit in <env>/bin, so Python finds <env>/pyvenv.cfg.
 * Its own argv is used only after checking it against ALLOWED; the environment
 * is ignored (isolated config: no PYTHON* variable, no user site, no current
 * folder on sys.path).
 */
#include <Python.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <string.h>

static int allowed(int argc, char **argv) {
    /* run --trigger schedule|watch ; check-access --out <file> */
    if (argc == 4 && !strcmp(argv[1], "run") && !strcmp(argv[2], "--trigger") &&
        (!strcmp(argv[3], "schedule") || !strcmp(argv[3], "watch")))
        return 1;
    if (argc == 4 && !strcmp(argv[1], "check-access") && !strcmp(argv[2], "--out") &&
        argv[3][0] == '/')
        return 1;
    return 0;
}

int main(int argc, char **argv) {
    if (!allowed(argc, argv)) {
        fprintf(stderr, "flib-launcher: runs only flib's scheduled commands\n");
        return 64;
    }
    char self[4096];
    uint32_t size = sizeof self;
    if (_NSGetExecutablePath(self, &size) != 0) return 70;

    PyConfig config;
    PyConfig_InitIsolatedConfig(&config); /* -I: isolated, -E, -s, no cwd on path */
    config.parse_argv = 0;                /* our argv is data for flib, never options */
    config.safe_path = 1;
    config.user_site_directory = 0;
    config.use_environment = 0;
    config.write_bytecode = 0;
    PyStatus status = PyConfig_SetBytesString(&config, &config.executable, self);
    if (PyStatus_Exception(status)) goto fail;
    status = PyConfig_SetBytesString(&config, &config.program_name, self);
    if (PyStatus_Exception(status)) goto fail;
    status = PyConfig_SetString(&config, &config.run_module, L"file_librarian");
    if (PyStatus_Exception(status)) goto fail;
    status = PyConfig_SetBytesArgv(&config, argc, argv);
    if (PyStatus_Exception(status)) goto fail;
    status = Py_InitializeFromConfig(&config);
    if (PyStatus_Exception(status)) goto fail;
    PyConfig_Clear(&config);
    return Py_RunMain();

fail:
    PyConfig_Clear(&config);
    Py_ExitStatusException(status);
}
