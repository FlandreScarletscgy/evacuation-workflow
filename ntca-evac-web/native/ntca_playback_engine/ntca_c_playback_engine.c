/*
 * ntca-evac-web local playback derivative.
 *
 * Algorithm source snapshot:
 *   ntca-evac-desktop/c_engine/src/ntca_c_engine.c
 *   sha256 109487b3534f20fa9c72b6401643a8694181ccde14bc4023bb69dcdc2113cee7
 *
 * The simulation phases and decisions are unchanged.  This derivative only
 * appends engine-native agent identity and BufferGrid slot state to frames v2.
 */
#include <omp.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#if defined(_WIN32)
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#endif

#define NO_CELL (-1)
#define ACTION_NONE 0
#define ACTION_EXIT 1
#define ACTION_TRANSFER 2

typedef struct {
    int cell_count;
    int agent_count;
    int max_steps;
    int block_count;
    int group_count;
    int option_count;
    int buffer_count;
    int slot_total;
    int dispatch_count;
    int *cell_group_offsets;
    int *cell_block;
    int *group_offsets;
    int *option_cells;
    int *action_kind;
    int *source_action;
    int *source_slot;
    int *buffer_slot_offsets;
    int *buffer_entry_cells;
    int *buffer_capacity;
    int *dispatch_order;
    int *initial_cells;
} Plan;

typedef struct {
    int steps;
    int evac_time;
    int evacuated;
    int active;
    int transfers;
    int dispatched;
    int max_buffered;
    double seconds;
} Result;

typedef struct {
    volatile int count;
    volatile int sense;
    int total;
} SpinBarrier;

typedef struct {
    int exits;
    int buffered;
    int transfers;
    char padding[64 - 3 * (int)sizeof(int)];
} ThreadStats;

static double now_seconds(void) {
#if defined(_WIN32)
    static LARGE_INTEGER frequency;
    static int initialized = 0;
    LARGE_INTEGER counter;
    if (!initialized) {
        QueryPerformanceFrequency(&frequency);
        initialized = 1;
    }
    QueryPerformanceCounter(&counter);
    return (double)counter.QuadPart / (double)frequency.QuadPart;
#else
    return omp_get_wtime();
#endif
}

static void spin_barrier_init(SpinBarrier *barrier, int total) {
    barrier->total = total;
    barrier->count = total;
    barrier->sense = 0;
}

static void cpu_relax(void) {
#if defined(__x86_64__) || defined(__i386__)
    __asm__ __volatile__("pause" ::: "memory");
#elif defined(__aarch64__)
    __asm__ __volatile__("yield" ::: "memory");
#else
    __sync_synchronize();
#endif
}

static void spin_barrier_wait(SpinBarrier *barrier, int *local_sense) {
    if (barrier->total <= 1) {
        return;
    }
    *local_sense = 1 - *local_sense;
    if (__sync_sub_and_fetch(&barrier->count, 1) == 0) {
        barrier->count = barrier->total;
        __sync_synchronize();
        barrier->sense = *local_sense;
    } else {
        while (barrier->sense != *local_sense) {
            cpu_relax();
        }
        __sync_synchronize();
    }
}

static void write_frame(
    FILE *frames,
    const Plan *p,
    int step,
    int active_total,
    int buffered_total,
    int transfers_this_step,
    int dispatched_this_step,
    int exits_this_step,
    const int *occupied,
    const int *agent_cell,
    const unsigned char *active,
    const int *buffer_occupant
) {
    if (frames == NULL) {
        return;
    }
    int occupied_count = 0;
    for (int cell = 0; cell < p->cell_count; ++cell) {
        if (occupied[cell] > 0) {
            occupied_count++;
        }
    }
    int evacuated_total = p->agent_count - active_total;
    fprintf(
        frames,
        "step %d %d %d %d %d %d %d %d",
        step,
        active_total,
        evacuated_total,
        buffered_total,
        transfers_this_step,
        dispatched_this_step,
        exits_this_step,
        occupied_count
    );
    for (int cell = 0; cell < p->cell_count; ++cell) {
        if (occupied[cell] > 0) {
            fprintf(frames, " %d", cell);
        }
    }

    fprintf(frames, " tracks %d", active_total);
    for (int agent_id = 0; agent_id < p->agent_count; ++agent_id) {
        if (!active[agent_id]) {
            continue;
        }
        int cell = agent_cell[agent_id];
        int buffer_slot = NO_CELL;
        if (cell == NO_CELL) {
            for (int slot = 0; slot < p->slot_total; ++slot) {
                if (buffer_occupant[slot] == agent_id) {
                    buffer_slot = slot;
                    break;
                }
            }
        }
        fprintf(frames, " %d %d %d", agent_id, cell, buffer_slot);
    }
    fputc('\n', frames);
}

static int cmp_double(const void *a, const void *b) {
    double da = *(const double *)a;
    double db = *(const double *)b;
    return (da > db) - (da < db);
}

static void *xcalloc(size_t count, size_t size) {
    void *ptr = calloc(count, size);
    if (!ptr) {
        fprintf(stderr, "allocation failed\n");
        exit(2);
    }
    return ptr;
}

static void *xrealloc(void *ptr, size_t size) {
    void *next = realloc(ptr, size);
    if (!next) {
        fprintf(stderr, "allocation failed\n");
        exit(2);
    }
    return next;
}

static int read_int(FILE *fp) {
    int value = 0;
    if (fscanf(fp, "%d", &value) != 1) {
        fprintf(stderr, "failed to read plan integer\n");
        exit(2);
    }
    return value;
}

static void read_array(FILE *fp, int *values, int count) {
    for (int i = 0; i < count; ++i) {
        values[i] = read_int(fp);
    }
}

static Plan load_plan(const char *path) {
    FILE *fp = fopen(path, "r");
    if (!fp) {
        perror(path);
        exit(2);
    }
    char header[256];
    if (!fgets(header, sizeof(header), fp)) {
        fprintf(stderr, "empty plan\n");
        exit(2);
    }
    Plan p;
    p.cell_count = read_int(fp);
    p.agent_count = read_int(fp);
    p.max_steps = read_int(fp);
    p.block_count = read_int(fp);
    p.group_count = read_int(fp);
    p.option_count = read_int(fp);
    p.buffer_count = read_int(fp);
    p.slot_total = read_int(fp);
    p.dispatch_count = read_int(fp);
    p.cell_group_offsets = xcalloc((size_t)p.cell_count + 1, sizeof(int));
    p.cell_block = xcalloc((size_t)p.cell_count, sizeof(int));
    p.group_offsets = xcalloc((size_t)p.group_count + 1, sizeof(int));
    p.option_cells = xcalloc((size_t)p.option_count, sizeof(int));
    p.action_kind = xcalloc((size_t)p.cell_count, sizeof(int));
    p.source_action = xcalloc((size_t)p.cell_count, sizeof(int));
    p.source_slot = xcalloc((size_t)p.cell_count, sizeof(int));
    p.buffer_slot_offsets = xcalloc((size_t)p.buffer_count + 1, sizeof(int));
    p.buffer_entry_cells = xcalloc((size_t)p.slot_total, sizeof(int));
    p.buffer_capacity = xcalloc((size_t)p.buffer_count, sizeof(int));
    p.dispatch_order = xcalloc((size_t)p.dispatch_count, sizeof(int));
    p.initial_cells = xcalloc((size_t)p.agent_count, sizeof(int));
    read_array(fp, p.cell_group_offsets, p.cell_count + 1);
    read_array(fp, p.cell_block, p.cell_count);
    read_array(fp, p.group_offsets, p.group_count + 1);
    read_array(fp, p.option_cells, p.option_count);
    read_array(fp, p.action_kind, p.cell_count);
    read_array(fp, p.source_action, p.cell_count);
    read_array(fp, p.source_slot, p.cell_count);
    read_array(fp, p.buffer_slot_offsets, p.buffer_count + 1);
    read_array(fp, p.buffer_entry_cells, p.slot_total);
    read_array(fp, p.buffer_capacity, p.buffer_count);
    read_array(fp, p.dispatch_order, p.dispatch_count);
    read_array(fp, p.initial_cells, p.agent_count);
    fclose(fp);
    return p;
}

static uint64_t mix64(uint64_t x) {
    x ^= x >> 30;
    x *= 0xbf58476d1ce4e5b9ULL;
    x ^= x >> 27;
    x *= 0x94d049bb133111ebULL;
    x ^= x >> 31;
    return x;
}

static int choose_target(const Plan *p, const int *occupied, int agent_id, int cell, int step) {
    int g0 = p->cell_group_offsets[cell];
    int g1 = p->cell_group_offsets[cell + 1];
    for (int g = g0; g < g1; ++g) {
        int o0 = p->group_offsets[g];
        int o1 = p->group_offsets[g + 1];
        int open_count = 0;
        int first_open = NO_CELL;
        for (int o = o0; o < o1; ++o) {
            int target = p->option_cells[o];
            if (occupied[target] <= 0) {
                if (open_count == 0) {
                    first_open = target;
                }
                open_count++;
            }
        }
        if (open_count == 0) {
            continue;
        }
        if (open_count == 1) {
            return first_open;
        }
        uint64_t h = mix64((uint64_t)(agent_id + 1) * 1000003ULL
            ^ (uint64_t)(cell + 11) * 9176ULL
            ^ (uint64_t)(step + 17) * 65537ULL);
        int pick = (int)(h % (uint64_t)open_count);
        for (int o = o0; o < o1; ++o) {
            int target = p->option_cells[o];
            if (occupied[target] <= 0) {
                if (pick == 0) {
                    return target;
                }
                pick--;
            }
        }
    }
    return NO_CELL;
}

static int absolute_slot(const Plan *p, int action, int slot) {
    return p->buffer_slot_offsets[action] + slot;
}

static int apply_one_action(
    const Plan *p,
    int *agent_cell,
    unsigned char *active,
    int *occupied,
    int *buffer_occupant,
    int agent_id,
    int *active_total,
    int *buffered_total,
    int *transfers
) {
    if (!active[agent_id]) {
        return 0;
    }
    int cell = agent_cell[agent_id];
    if (cell == NO_CELL) {
        return 0;
    }
    int kind = p->action_kind[cell];
    if (kind == ACTION_NONE) {
        return 0;
    }
    if (kind == ACTION_EXIT) {
        if (occupied[cell] > 0) occupied[cell]--;
        agent_cell[agent_id] = NO_CELL;
        active[agent_id] = 0;
        (*active_total)--;
        return 1;
    }
    int action = p->source_action[cell];
    int slot = p->source_slot[cell];
    if (action < 0 || slot < 0) {
        return 0;
    }
    int abs_slot = absolute_slot(p, action, slot);
    if (buffer_occupant[abs_slot] != NO_CELL) {
        return 0;
    }
    if (occupied[cell] > 0) occupied[cell]--;
    agent_cell[agent_id] = NO_CELL;
    buffer_occupant[abs_slot] = agent_id;
    (*buffered_total)++;
    (*transfers)++;
    return 2;
}

static int dispatch_buffers(
    const Plan *p,
    int *agent_cell,
    int *occupied,
    int *buffer_occupant,
    int *buffered_total
) {
    int dispatched = 0;
    for (int oi = 0; oi < p->dispatch_count; ++oi) {
        int action = p->dispatch_order[oi];
        int start = p->buffer_slot_offsets[action];
        int end = p->buffer_slot_offsets[action + 1];
        int capacity = p->buffer_capacity[action];
        int slot_count = end - start;
        if (capacity > slot_count) {
            capacity = slot_count;
        }
        while (capacity > 0) {
            int found = -1;
            for (int s = start; s < end; ++s) {
                int agent_id = buffer_occupant[s];
                if (agent_id == NO_CELL) {
                    continue;
                }
                int entry = p->buffer_entry_cells[s];
                if (occupied[entry] <= 0) {
                    found = s;
                    break;
                }
            }
            if (found < 0) {
                break;
            }
            int agent_id = buffer_occupant[found];
            int entry = p->buffer_entry_cells[found];
            buffer_occupant[found] = NO_CELL;
            agent_cell[agent_id] = entry;
            occupied[entry]++;
            (*buffered_total)--;
            dispatched++;
            capacity--;
        }
    }
    return dispatched;
}

static Result run_sim(const Plan *p, int threads) {
    int *agent_cell = xcalloc((size_t)p->agent_count, sizeof(int));
    unsigned char *active = xcalloc((size_t)p->agent_count, sizeof(unsigned char));
    int *occupied = xcalloc((size_t)p->cell_count, sizeof(unsigned char));
    int *buffer_occupant = xcalloc((size_t)p->slot_total, sizeof(int));
    int *winner = xcalloc((size_t)p->cell_count, sizeof(int));
    int *moved = xcalloc((size_t)p->agent_count, sizeof(int));
    unsigned char *moved_flag = xcalloc((size_t)p->agent_count, sizeof(unsigned char));
    int local_winner_count = p->cell_count * threads;
    int *local_winner = xcalloc((size_t)local_winner_count, sizeof(int));
    for (int i = 0; i < p->slot_total; ++i) {
        buffer_occupant[i] = NO_CELL;
    }
    int active_total = 0;
    for (int i = 0; i < p->agent_count; ++i) {
        int cell = p->initial_cells[i];
        agent_cell[i] = cell;
        active[i] = cell != NO_CELL;
        if (cell != NO_CELL) {
            occupied[cell]++;
            active_total++;
        }
    }

    int buffered_total = 0;
    int transfers = 0;
    int dispatched = 0;
    int max_buffered = 0;
    int steps = 0;
    double t0 = now_seconds();
    int stop = 0;
    int phase_transfers = 0;
    int phase_exits = 0;
    int phase_buffered = 0;
    omp_set_num_threads(threads);
    #pragma omp parallel shared(stop, active_total, buffered_total, transfers, dispatched, max_buffered, steps)
    {
        int tid = omp_get_thread_num();
        int *lw = local_winner + tid * p->cell_count;
        for (int step = 0; step < p->max_steps; ++step) {
            #pragma omp single
            {
                stop = active_total <= 0;
                phase_transfers = 0;
                phase_exits = 0;
                phase_buffered = 0;
            }
            #pragma omp barrier
            if (stop) {
                break;
            }

            #pragma omp for schedule(static) reduction(+:phase_transfers, phase_exits, phase_buffered)
            for (int agent_id = 0; agent_id < p->agent_count; ++agent_id) {
                if (!active[agent_id]) {
                    continue;
                }
                int cell = agent_cell[agent_id];
                if (cell == NO_CELL) {
                    continue;
                }
                int kind = p->action_kind[cell];
                if (kind == ACTION_EXIT) {
                    if (occupied[cell] > 0) occupied[cell]--;
                    agent_cell[agent_id] = NO_CELL;
                    active[agent_id] = 0;
                    phase_exits++;
                } else if (kind == ACTION_TRANSFER) {
                    int action = p->source_action[cell];
                    int slot = p->source_slot[cell];
                    if (action >= 0 && slot >= 0) {
                        int abs_slot = absolute_slot(p, action, slot);
                        if (buffer_occupant[abs_slot] == NO_CELL) {
                            if (occupied[cell] > 0) occupied[cell]--;
                            agent_cell[agent_id] = NO_CELL;
                            buffer_occupant[abs_slot] = agent_id;
                            phase_transfers++;
                            phase_buffered++;
                        }
                    }
                }
            }

            #pragma omp single
            {
                active_total -= phase_exits;
                transfers += phase_transfers;
                buffered_total += phase_buffered;
                phase_transfers = 0;
                phase_exits = 0;
                phase_buffered = 0;
            }
            #pragma omp barrier

            #pragma omp for schedule(static)
            for (int i = 0; i < local_winner_count; ++i) {
                local_winner[i] = NO_CELL;
            }
            #pragma omp for schedule(static)
            for (int i = 0; i < p->agent_count; ++i) {
                moved_flag[i] = 0;
            }

            #pragma omp for schedule(static)
            for (int agent_id = 0; agent_id < p->agent_count; ++agent_id) {
                if (!active[agent_id]) {
                    continue;
                }
                int cell = agent_cell[agent_id];
                if (cell == NO_CELL) {
                    continue;
                }
                int target = choose_target(p, occupied, agent_id, cell, step);
                if (target == NO_CELL) {
                    continue;
                }
                int current = lw[target];
                if (current == NO_CELL || agent_id < current) {
                    lw[target] = agent_id;
                }
            }

            #pragma omp for schedule(static)
            for (int cell = 0; cell < p->cell_count; ++cell) {
                int best = NO_CELL;
                for (int t = 0; t < threads; ++t) {
                    int candidate = local_winner[t * p->cell_count + cell];
                    if (candidate != NO_CELL && (best == NO_CELL || candidate < best)) {
                        best = candidate;
                    }
                }
                winner[cell] = best;
            }

            #pragma omp for schedule(static)
            for (int target = 0; target < p->cell_count; ++target) {
                int agent_id = winner[target];
                if (agent_id == NO_CELL || !active[agent_id] || occupied[target] > 0) {
                    continue;
                }
                int source = agent_cell[agent_id];
                if (source == NO_CELL) {
                    continue;
                }
                if (occupied[source] > 0) occupied[source]--;
                occupied[target]++;
                agent_cell[agent_id] = target;
                moved_flag[agent_id] = 1;
            }

            #pragma omp for schedule(static) reduction(+:phase_transfers, phase_exits, phase_buffered)
            for (int agent_id = 0; agent_id < p->agent_count; ++agent_id) {
                if (!moved_flag[agent_id] || !active[agent_id]) {
                    continue;
                }
                int cell = agent_cell[agent_id];
                if (cell == NO_CELL) {
                    continue;
                }
                int kind = p->action_kind[cell];
                if (kind == ACTION_EXIT) {
                    if (occupied[cell] > 0) occupied[cell]--;
                    agent_cell[agent_id] = NO_CELL;
                    active[agent_id] = 0;
                    phase_exits++;
                } else if (kind == ACTION_TRANSFER) {
                    int action = p->source_action[cell];
                    int slot = p->source_slot[cell];
                    if (action >= 0 && slot >= 0) {
                        int abs_slot = absolute_slot(p, action, slot);
                        if (buffer_occupant[abs_slot] == NO_CELL) {
                            if (occupied[cell] > 0) occupied[cell]--;
                            agent_cell[agent_id] = NO_CELL;
                            buffer_occupant[abs_slot] = agent_id;
                            phase_transfers++;
                            phase_buffered++;
                        }
                    }
                }
            }

            #pragma omp single
            {
                active_total -= phase_exits;
                transfers += phase_transfers;
                buffered_total += phase_buffered;
                phase_transfers = 0;
                phase_exits = 0;
                phase_buffered = 0;
                dispatched += dispatch_buffers(p, agent_cell, occupied, buffer_occupant, &buffered_total);
                if (buffered_total > max_buffered) {
                    max_buffered = buffered_total;
                }
                steps++;
            }
            #pragma omp barrier
        }
    }
    double seconds = now_seconds() - t0;
    Result r;
    r.steps = steps;
    r.evac_time = active_total <= 0 ? steps : -1;
    r.evacuated = p->agent_count - active_total;
    r.active = active_total;
    r.transfers = transfers;
    r.dispatched = dispatched;
    r.max_buffered = max_buffered;
    r.seconds = seconds;
    free(agent_cell);
    free(active);
    free(occupied);
    free(buffer_occupant);
    free(winner);
    free(moved);
    free(moved_flag);
    free(local_winner);
    return r;
}


static Result run_sim_safe(const Plan *p, int threads) {
    int *agent_cell = xcalloc((size_t)p->agent_count, sizeof(int));
    unsigned char *active = xcalloc((size_t)p->agent_count, sizeof(unsigned char));
    int *occupied = xcalloc((size_t)p->cell_count, sizeof(int));
    int *buffer_occupant = xcalloc((size_t)p->slot_total, sizeof(int));
    int *winner = xcalloc((size_t)p->cell_count, sizeof(int));
    int *moved = xcalloc((size_t)p->agent_count, sizeof(int));
    int local_winner_count = p->cell_count * threads;
    int *local_winner = xcalloc((size_t)local_winner_count, sizeof(int));
    for (int i = 0; i < p->slot_total; ++i) buffer_occupant[i] = NO_CELL;
    int active_total = 0;
    for (int i = 0; i < p->agent_count; ++i) {
        int cell = p->initial_cells[i];
        agent_cell[i] = cell;
        active[i] = cell != NO_CELL;
        if (cell != NO_CELL) {
            occupied[cell]++;
            active_total++;
        }
    }

    int buffered_total = 0;
    int transfers = 0;
    int dispatched = 0;
    int max_buffered = 0;
    int steps = 0;
    double t0 = now_seconds();
    omp_set_num_threads(threads);
    for (int step = 0; step < p->max_steps; ++step) {
        if (active_total <= 0) break;
        for (int agent_id = 0; agent_id < p->agent_count; ++agent_id) {
            apply_one_action(p, agent_cell, active, occupied, buffer_occupant,
                agent_id, &active_total, &buffered_total, &transfers);
        }
        if (active_total <= 0) {
            steps++;
            break;
        }
        for (int i = 0; i < local_winner_count; ++i) local_winner[i] = NO_CELL;

        #pragma omp parallel
        {
            int tid = omp_get_thread_num();
            int *lw = local_winner + tid * p->cell_count;
            #pragma omp for schedule(static)
            for (int agent_id = 0; agent_id < p->agent_count; ++agent_id) {
                if (!active[agent_id]) continue;
                int cell = agent_cell[agent_id];
                if (cell == NO_CELL) continue;
                int target = choose_target(p, occupied, agent_id, cell, step);
                if (target == NO_CELL) continue;
                int current = lw[target];
                if (current == NO_CELL || agent_id < current) lw[target] = agent_id;
            }
        }

        for (int cell = 0; cell < p->cell_count; ++cell) {
            int best = NO_CELL;
            for (int tid = 0; tid < threads; ++tid) {
                int candidate = local_winner[tid * p->cell_count + cell];
                if (candidate != NO_CELL && (best == NO_CELL || candidate < best)) best = candidate;
            }
            winner[cell] = best;
        }

        int moved_count = 0;
        for (int target = 0; target < p->cell_count; ++target) {
            int agent_id = winner[target];
            if (agent_id == NO_CELL || !active[agent_id] || occupied[target] > 0) continue;
            int source = agent_cell[agent_id];
            if (source == NO_CELL) continue;
            if (occupied[source] > 0) occupied[source]--;
            occupied[target]++;
            agent_cell[agent_id] = target;
            moved[moved_count++] = agent_id;
        }

        for (int i = 0; i < moved_count; ++i) {
            apply_one_action(p, agent_cell, active, occupied, buffer_occupant,
                moved[i], &active_total, &buffered_total, &transfers);
        }
        dispatched += dispatch_buffers(p, agent_cell, occupied, buffer_occupant, &buffered_total);
        if (buffered_total > max_buffered) max_buffered = buffered_total;
        steps++;
    }
    double seconds = now_seconds() - t0;
    Result r;
    r.steps = steps;
    r.evac_time = active_total <= 0 ? steps : -1;
    r.evacuated = p->agent_count - active_total;
    r.active = active_total;
    r.transfers = transfers;
    r.dispatched = dispatched;
    r.max_buffered = max_buffered;
    r.seconds = seconds;
    free(agent_cell); free(active); free(occupied); free(buffer_occupant);
    free(winner); free(moved); free(local_winner);
    return r;
}

static int *make_cell_owner(const Plan *p, int threads) {
    int *cell_owner = xcalloc((size_t)p->cell_count, sizeof(int));
    int *block_owner = xcalloc((size_t)p->block_count, sizeof(int));
    long *block_weight = xcalloc((size_t)p->block_count, sizeof(long));
    long *thread_weight = xcalloc((size_t)threads, sizeof(long));
    unsigned char *assigned = xcalloc((size_t)p->block_count, sizeof(unsigned char));

    for (int cell = 0; cell < p->cell_count; ++cell) {
        int block = p->cell_block[cell];
        if (block >= 0 && block < p->block_count) {
            block_weight[block] += 1;
        }
    }
    for (int agent_id = 0; agent_id < p->agent_count; ++agent_id) {
        int cell = p->initial_cells[agent_id];
        if (cell == NO_CELL) {
            continue;
        }
        int block = p->cell_block[cell];
        if (block >= 0 && block < p->block_count) {
            block_weight[block] += 16;
        }
    }

    for (int assigned_count = 0; assigned_count < p->block_count; ++assigned_count) {
        int block = -1;
        long best_weight = -1;
        for (int b = 0; b < p->block_count; ++b) {
            if (!assigned[b] && block_weight[b] > best_weight) {
                block = b;
                best_weight = block_weight[b];
            }
        }
        int owner = 0;
        long best_load = thread_weight[0];
        for (int t = 1; t < threads; ++t) {
            if (thread_weight[t] < best_load) {
                owner = t;
                best_load = thread_weight[t];
            }
        }
        assigned[block] = 1;
        block_owner[block] = owner;
        thread_weight[owner] += best_weight > 0 ? best_weight : 1;
    }

    for (int cell = 0; cell < p->cell_count; ++cell) {
        int block = p->cell_block[cell];
        cell_owner[cell] = (block >= 0 && block < p->block_count) ? block_owner[block] : 0;
    }

    free(block_owner);
    free(block_weight);
    free(thread_weight);
    free(assigned);
    return cell_owner;
}

static int apply_owned_action(
    const Plan *p,
    int *agent_cell,
    unsigned char *active,
    int *occupied,
    int *buffer_occupant,
    int agent_id,
    int *agent_owner,
    int *exits,
    int *buffered,
    int *transfers
) {
    if (!active[agent_id]) {
        return 0;
    }
    int cell = agent_cell[agent_id];
    if (cell == NO_CELL) {
        return 0;
    }
    int kind = p->action_kind[cell];
    if (kind == ACTION_NONE) {
        return 0;
    }
    if (kind == ACTION_EXIT) {
        if (occupied[cell] > 0) {
            occupied[cell]--;
        }
        agent_cell[agent_id] = NO_CELL;
        agent_owner[agent_id] = NO_CELL;
        active[agent_id] = 0;
        (*exits)++;
        return 1;
    }

    int action = p->source_action[cell];
    int slot = p->source_slot[cell];
    if (action < 0 || slot < 0) {
        return 0;
    }
    int abs_slot = absolute_slot(p, action, slot);
    if (buffer_occupant[abs_slot] != NO_CELL) {
        return 0;
    }
    if (occupied[cell] > 0) {
        occupied[cell]--;
    }
    agent_cell[agent_id] = NO_CELL;
    agent_owner[agent_id] = NO_CELL;
    buffer_occupant[abs_slot] = agent_id;
    (*buffered)++;
    (*transfers)++;
    return 2;
}

static void append_thread_agent(
    int **thread_agents,
    int *thread_agent_counts,
    int *thread_agent_caps,
    int owner,
    int agent_id
) {
    if (thread_agent_counts[owner] >= thread_agent_caps[owner]) {
        int next_cap = thread_agent_caps[owner] > 0 ? thread_agent_caps[owner] * 2 : 256;
        thread_agents[owner] = xrealloc(thread_agents[owner], (size_t)next_cap * sizeof(int));
        thread_agent_caps[owner] = next_cap;
    }
    thread_agents[owner][thread_agent_counts[owner]++] = agent_id;
}

static int dispatch_buffers_block_owned(
    const Plan *p,
    int *agent_cell,
    int *occupied,
    int *buffer_occupant,
    int *buffered_total,
    const int *cell_owner,
    int **thread_agents,
    int *thread_agent_counts,
    int *thread_agent_caps,
    int *agent_owner,
    int *agent_list_owner
) {
    int dispatched = 0;
    for (int oi = 0; oi < p->dispatch_count; ++oi) {
        int action = p->dispatch_order[oi];
        int start = p->buffer_slot_offsets[action];
        int end = p->buffer_slot_offsets[action + 1];
        int capacity = p->buffer_capacity[action];
        int slot_count = end - start;
        if (capacity > slot_count) {
            capacity = slot_count;
        }
        while (capacity > 0) {
            int found = -1;
            for (int s = start; s < end; ++s) {
                int agent_id = buffer_occupant[s];
                if (agent_id == NO_CELL) {
                    continue;
                }
                int entry = p->buffer_entry_cells[s];
                if (occupied[entry] <= 0) {
                    found = s;
                    break;
                }
            }
            if (found < 0) {
                break;
            }
            int agent_id = buffer_occupant[found];
            int entry = p->buffer_entry_cells[found];
            int owner = cell_owner[entry];
            int previous_list_owner = agent_list_owner[agent_id];
            buffer_occupant[found] = NO_CELL;
            agent_cell[agent_id] = entry;
            agent_owner[agent_id] = owner;
            occupied[entry]++;
            (*buffered_total)--;
            dispatched++;
            capacity--;
            if (previous_list_owner != owner) {
                append_thread_agent(
                    thread_agents,
                    thread_agent_counts,
                    thread_agent_caps,
                    owner,
                    agent_id
                );
                agent_list_owner[agent_id] = owner;
            }
        }
    }
    return dispatched;
}

static Result run_sim_block_owned(const Plan *p, int threads, FILE *frames) {
    int *agent_cell = xcalloc((size_t)p->agent_count, sizeof(int));
    unsigned char *active = xcalloc((size_t)p->agent_count, sizeof(unsigned char));
    int *occupied = xcalloc((size_t)p->cell_count, sizeof(int));
    int *buffer_occupant = xcalloc((size_t)p->slot_total, sizeof(int));
    int *winner = xcalloc((size_t)p->cell_count, sizeof(int));
    int *cell_owner = make_cell_owner(p, threads);
    ThreadStats *phase = xcalloc((size_t)threads, sizeof(ThreadStats));
    int *thread_cell_offsets = xcalloc((size_t)threads + 1, sizeof(int));
    int *thread_cell_cursor = xcalloc((size_t)threads, sizeof(int));
    int *thread_cells = xcalloc((size_t)p->cell_count, sizeof(int));
    int **thread_agents = xcalloc((size_t)threads, sizeof(int *));
    int *thread_agent_counts = xcalloc((size_t)threads, sizeof(int));
    int *thread_agent_caps = xcalloc((size_t)threads, sizeof(int));
    int *agent_owner = xcalloc((size_t)p->agent_count, sizeof(int));
    int *agent_list_owner = xcalloc((size_t)p->agent_count, sizeof(int));

    for (int i = 0; i < p->slot_total; ++i) {
        buffer_occupant[i] = NO_CELL;
    }
    for (int i = 0; i < p->agent_count; ++i) {
        agent_owner[i] = NO_CELL;
        agent_list_owner[i] = NO_CELL;
    }
    for (int i = 0; i < p->cell_count; ++i) {
        winner[i] = NO_CELL;
        thread_cell_offsets[cell_owner[i] + 1]++;
    }
    for (int t = 1; t <= threads; ++t) {
        thread_cell_offsets[t] += thread_cell_offsets[t - 1];
    }
    for (int t = 0; t < threads; ++t) {
        thread_cell_cursor[t] = thread_cell_offsets[t];
    }
    for (int cell = 0; cell < p->cell_count; ++cell) {
        int owner = cell_owner[cell];
        thread_cells[thread_cell_cursor[owner]++] = cell;
    }

    int active_total = 0;
    for (int i = 0; i < p->agent_count; ++i) {
        int cell = p->initial_cells[i];
        agent_cell[i] = cell;
        active[i] = cell != NO_CELL;
        if (cell != NO_CELL) {
            occupied[cell]++;
            active_total++;
            int owner = cell_owner[cell];
            append_thread_agent(thread_agents, thread_agent_counts, thread_agent_caps, owner, i);
            agent_owner[i] = owner;
            agent_list_owner[i] = owner;
        }
    }

    int buffered_total = 0;
    int transfers = 0;
    int dispatched = 0;
    int max_buffered = 0;
    int steps = 0;
    volatile int stop = active_total <= 0;

    if (frames != NULL) {
        fprintf(
            frames,
            "# ntca c frames v2 cells=%d agents=%d max_steps=%d blocks=%d\n",
            p->cell_count,
            p->agent_count,
            p->max_steps,
            p->block_count
        );
    }

    double t0 = now_seconds();
    double frame_seconds = 0.0;
    omp_set_num_threads(threads);
    SpinBarrier barrier;
    spin_barrier_init(&barrier, threads);
    #pragma omp parallel shared(active_total, buffered_total, transfers, dispatched, max_buffered, steps, stop, barrier)
    {
        int tid = omp_get_thread_num();
        int local_sense = 0;
        int cell_start = thread_cell_offsets[tid];
        int cell_end = thread_cell_offsets[tid + 1];
        for (int step = 0; step < p->max_steps; ++step) {
            if (stop) {
                break;
            }

            int compacted_count = 0;
            int agent_count_for_thread = thread_agent_counts[tid];
            int *agents_for_thread = thread_agents[tid];
            for (int index = 0; index < agent_count_for_thread; ++index) {
                int agent_id = agents_for_thread[index];
                if (agent_owner[agent_id] == tid) {
                    agents_for_thread[compacted_count++] = agent_id;
                } else if (agent_list_owner[agent_id] == tid) {
                    agent_list_owner[agent_id] = NO_CELL;
                }
            }
            thread_agent_counts[tid] = compacted_count;

            phase[tid].exits = 0;
            phase[tid].buffered = 0;
            phase[tid].transfers = 0;

            agent_count_for_thread = thread_agent_counts[tid];
            agents_for_thread = thread_agents[tid];
            for (int index = 0; index < agent_count_for_thread; ++index) {
                int agent_id = agents_for_thread[index];
                int cell = agent_cell[agent_id];
                if (!active[agent_id] || cell == NO_CELL || cell_owner[cell] != tid) {
                    continue;
                }
                apply_owned_action(
                    p,
                    agent_cell,
                    active,
                    occupied,
                    buffer_occupant,
                    agent_id,
                    agent_owner,
                    &phase[tid].exits,
                    &phase[tid].buffered,
                    &phase[tid].transfers
                );
            }

            for (int index = cell_start; index < cell_end; ++index) {
                winner[thread_cells[index]] = NO_CELL;
            }

            agent_count_for_thread = thread_agent_counts[tid];
            agents_for_thread = thread_agents[tid];
            for (int index = 0; index < agent_count_for_thread; ++index) {
                int agent_id = agents_for_thread[index];
                int cell = agent_cell[agent_id];
                if (!active[agent_id] || cell == NO_CELL || cell_owner[cell] != tid) {
                    continue;
                }
                int target = choose_target(p, occupied, agent_id, cell, step);
                if (target == NO_CELL || cell_owner[target] != tid) {
                    continue;
                }
                int current = winner[target];
                if (current == NO_CELL || agent_id < current) {
                    winner[target] = agent_id;
                }
            }

            for (int index = cell_start; index < cell_end; ++index) {
                int target = thread_cells[index];
                int agent_id = winner[target];
                if (agent_id == NO_CELL || !active[agent_id] || occupied[target] > 0) {
                    continue;
                }
                int source = agent_cell[agent_id];
                if (source == NO_CELL || cell_owner[source] != tid) {
                    continue;
                }
                if (occupied[source] > 0) {
                    occupied[source]--;
                }
                occupied[target]++;
                agent_cell[agent_id] = target;
                apply_owned_action(
                    p,
                    agent_cell,
                    active,
                    occupied,
                    buffer_occupant,
                    agent_id,
                    agent_owner,
                    &phase[tid].exits,
                    &phase[tid].buffered,
                    &phase[tid].transfers
                );
            }

            spin_barrier_wait(&barrier, &local_sense);
            if (tid == 0) {
                int exits = 0;
                int buffered = 0;
                int step_transfers = 0;
                for (int t = 0; t < threads; ++t) {
                    exits += phase[t].exits;
                    buffered += phase[t].buffered;
                    step_transfers += phase[t].transfers;
                }
                active_total -= exits;
                buffered_total += buffered;
                transfers += step_transfers;

                int step_dispatched = dispatch_buffers_block_owned(
                    p,
                    agent_cell,
                    occupied,
                    buffer_occupant,
                    &buffered_total,
                    cell_owner,
                    thread_agents,
                    thread_agent_counts,
                    thread_agent_caps,
                    agent_owner,
                    agent_list_owner
                );
                dispatched += step_dispatched;
                if (buffered_total > max_buffered) {
                    max_buffered = buffered_total;
                }
                steps++;
                if (frames != NULL) {
                    double frame_t0 = now_seconds();
                    write_frame(
                        frames,
                        p,
                        steps,
                        active_total,
                        buffered_total,
                        step_transfers,
                        step_dispatched,
                        exits,
                        occupied,
                        agent_cell,
                        active,
                        buffer_occupant
                    );
                    frame_seconds += now_seconds() - frame_t0;
                }
                stop = active_total <= 0;
            }
            spin_barrier_wait(&barrier, &local_sense);
        }
    }

    double seconds = now_seconds() - t0 - frame_seconds;
    if (seconds < 0.0) {
        seconds = 0.0;
    }
    Result r;
    r.steps = steps;
    r.evac_time = active_total <= 0 ? steps : -1;
    r.evacuated = p->agent_count - active_total;
    r.active = active_total;
    r.transfers = transfers;
    r.dispatched = dispatched;
    r.max_buffered = max_buffered;
    r.seconds = seconds;
    if (frames != NULL) {
        fprintf(
            frames,
            "summary %d %d %d %d %d %d %d %.9f\n",
            r.steps,
            r.evac_time,
            r.evacuated,
            r.active,
            r.transfers,
            r.dispatched,
            r.max_buffered,
            r.seconds
        );
        fflush(frames);
    }

    free(agent_cell);
    free(active);
    free(occupied);
    free(buffer_occupant);
    free(winner);
    free(cell_owner);
    free(phase);
    free(thread_cell_offsets);
    free(thread_cell_cursor);
    free(thread_cells);
    for (int t = 0; t < threads; ++t) {
        free(thread_agents[t]);
    }
    free(thread_agents);
    free(thread_agent_counts);
    free(thread_agent_caps);
    free(agent_owner);
    free(agent_list_owner);
    return r;
}

static int parse_positive_int(const char *text, const char *label) {
    char *end = NULL;
    long value = strtol(text, &end, 10);
    if (text[0] == '\0' || *end != '\0' || value <= 0 || value > INT_MAX) {
        fprintf(stderr, "invalid %s: %s\n", label, text);
        exit(2);
    }
    return (int)value;
}

static int parse_nonnegative_int(const char *text, const char *label) {
    char *end = NULL;
    long value = strtol(text, &end, 10);
    if (text[0] == '\0' || *end != '\0' || value < 0 || value > INT_MAX) {
        fprintf(stderr, "invalid %s: %s\n", label, text);
        exit(2);
    }
    return (int)value;
}

static void print_usage(const char *program) {
    printf("usage: %s [plan_path] [thread_count ...] [--samples N] [--warmup N] [--frames PATH]\n", program);
    printf("example: %s data/plan_8000.txt 1 2 4 8 16 --samples 30 --warmup 5\n", program);
    printf("gui example: %s data/plan_1000.txt 8 --samples 1 --warmup 0 --frames frames.txt\n", program);
}

int main(int argc, char **argv) {
    const char *path = NULL;
    const char *frames_path = NULL;
    int warmup = 4;
    int samples = 15;
    int thread_values[128];
    int thread_count = 0;

    for (int i = 1; i < argc; ++i) {
        if (strcmp(argv[i], "--help") == 0 || strcmp(argv[i], "-h") == 0) {
            print_usage(argv[0]);
            return 0;
        }
        if (strcmp(argv[i], "--samples") == 0) {
            if (i + 1 >= argc) {
                fprintf(stderr, "--samples requires a value\n");
                return 2;
            }
            samples = parse_positive_int(argv[++i], "samples");
            continue;
        }
        if (strcmp(argv[i], "--warmup") == 0) {
            if (i + 1 >= argc) {
                fprintf(stderr, "--warmup requires a value\n");
                return 2;
            }
            warmup = parse_nonnegative_int(argv[++i], "warmup");
            continue;
        }
        if (strcmp(argv[i], "--frames") == 0) {
            if (i + 1 >= argc) {
                fprintf(stderr, "--frames requires a path\n");
                return 2;
            }
            frames_path = argv[++i];
            continue;
        }
        if (path == NULL) {
            path = argv[i];
            continue;
        }
        if (thread_count >= (int)(sizeof(thread_values) / sizeof(thread_values[0]))) {
            fprintf(stderr, "too many thread counts\n");
            return 2;
        }
        thread_values[thread_count++] = parse_positive_int(argv[i], "thread count");
    }

    if (path == NULL) {
        path = "data/plan_1000.txt";
    }
    if (thread_count == 0) {
        thread_values[thread_count++] = 1;
        thread_values[thread_count++] = 2;
    }
    if (frames_path != NULL && thread_count > 1) {
        fprintf(stderr, "--frames supports one thread count; using the first one\n");
        thread_count = 1;
    }

    omp_set_dynamic(0);
    Plan p = load_plan(path);
    printf("plan=%s cells=%d blocks=%d agents=%d max_steps=%d buffers=%d slots=%d warmup=%d samples=%d\n",
        path, p.cell_count, p.block_count, p.agent_count, p.max_steps, p.buffer_count, p.slot_total, warmup, samples);
    for (int ti = 0; ti < thread_count; ++ti) {
        int threads = thread_values[ti];
        double total = 0.0;
        double best = 1e9;
        double *times = xcalloc((size_t)samples, sizeof(double));
        Result last;
        memset(&last, 0, sizeof(last));
        for (int repeat = 0; repeat < warmup + samples; ++repeat) {
            FILE *frames = NULL;
            if (frames_path != NULL && ti == 0 && repeat == warmup) {
                frames = fopen(frames_path, "w");
                if (frames == NULL) {
                    perror(frames_path);
                    return 2;
                }
            }
            Result r = run_sim_block_owned(&p, threads, frames);
            if (frames != NULL) {
                fclose(frames);
            }
            if (repeat >= warmup) {
                int index = repeat - warmup;
                times[index] = r.seconds;
                total += r.seconds;
                if (r.seconds < best) {
                    best = r.seconds;
                }
            }
            last = r;
        }
        qsort(times, samples, sizeof(double), cmp_double);
        double median = times[samples / 2];
        printf("threads=%d avg=%.9f median=%.9f best=%.9f steps=%d evac=%d evacuated=%d active=%d transfers=%d dispatched=%d max_buffered=%d\n",
            threads,
            total / (double)samples,
            median,
            best,
            last.steps,
            last.evac_time,
            last.evacuated,
            last.active,
            last.transfers,
            last.dispatched,
            last.max_buffered);
        free(times);
    }
    return 0;
}
