// monitor/include/private/storage_checks.h  |  Run a monitor storage check.
//
// The mode selects the supervised driver operation. A read carries the
// operator's decimal block number. See monitor/docs/operator.md.
//
// Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.

#pragma once
#include <md/drivers/nvme.h>
#include <md/hal/console.h>

void storage_check(const struct machine *state, const struct handoff *boot,
                   enum nvme_operation mode, const char *block);
