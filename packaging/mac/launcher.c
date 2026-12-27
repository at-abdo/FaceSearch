/* "Face Search" on macOS: starts the Python that is inside the app, and waits for it.
   With a file Resources/target (the small app in ~/Applications), starts the app written in it instead. */
#include <limits.h>
#include <mach-o/dyld.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;
static volatile pid_t child = 0;

static void pass_on(int sig) { if (child > 0) kill(child, sig); }

static int run(char **argv) {
    pid_t pid;
    int status;
    if (posix_spawn(&pid, argv[0], NULL, NULL, argv, environ) != 0) return -1;
    child = pid;
    while (waitpid(pid, &status, 0) < 0) { }
    return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
}

int main(int argc, char **argv) {
    char raw[PATH_MAX], path[PATH_MAX], file[PATH_MAX + 64], python[PATH_MAX + 64], script[PATH_MAX + 64];
    uint32_t size = sizeof raw;
    if (_NSGetExecutablePath(raw, &size) != 0 || !realpath(raw, path)) return 1;
    for (int i = 0; i < 2; i++) *strrchr(path, '/') = 0;            /* .../Face Search.app/Contents */

    snprintf(file, sizeof file, "%s/Resources/target", path);
    FILE *f = fopen(file, "r");
    if (f) {
        size_t n = fread(path, 1, sizeof path - 32, f);
        fclose(f);
        path[n] = 0;
        strcat(path, "/Contents");
    }
    snprintf(python, sizeof python, "%s/Resources/python/bin/python3", path);
    snprintf(script, sizeof script, "%s/Resources/app/face_search.py", path);
    if (access(python, X_OK) != 0) {
        char *alert[] = {"/usr/bin/osascript", "-e",
            "display alert \"Face Search is not installed any more\" message "
            "\"Install it again, or move this icon to the Trash.\" as critical", NULL};
        run(alert);
        return 1;
    }
    signal(SIGTERM, pass_on);
    signal(SIGINT, pass_on);
    signal(SIGHUP, pass_on);
    char **args = calloc((size_t) argc + 5, sizeof *args);
    int k = 0;
    args[k++] = python;
    args[k++] = "-EsB";                /* only the libraries of the app; write nothing in it */
    args[k++] = script;
    for (int i = 1; i < argc; i++) if (strncmp(argv[i], "-psn_", 5) != 0) args[k++] = argv[i];
    return run(args) & 255;
}
