#include <stdlib.h>

// The caller frees the returned strings. NULL means the operation failed.
char *radio345_tailnet_start(char *directory, char *receiver);
char *radio345_tailnet_start_with_auth(char *directory, char *receiver, char *auth_key);
char *radio345_tailnet_status(void);
void radio345_tailnet_stop(void);
