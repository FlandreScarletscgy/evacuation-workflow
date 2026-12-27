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
#else
#include <sched.h>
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
    int paper_mode;
    double delta_t;
    double floor_priority;
    uint64_t seed;
    double *block_interval;
    int *block_is_stair;
    double *option_weight;
    double *buffer_rate;
    int *buffer_upstream_block;
    int *initial_buffer;
    int *initial_from_stair;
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
    int moved;
    int blocked;
    char padding[64 - 5 * (int)sizeof(int)];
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

static void thread_yield(void) {
#if defined(_WIN32)
    SwitchToThread();
#else
    sched_yield();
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
        unsigned int spins = 0;
        while (barrier->sense != *local_sense) {
            cpu_relax();
            if (++spins == 1024U) {
                thread_yield();
                spins = 0;
            }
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
    int moves_this_step,
    int blocked_this_step,
    int active_blocks,
    const uint8_t *occupied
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
    if (p->paper_mode) {
        fprintf(
            frames,
            " paper %.17g %d %d %d",
            (double)step * p->delta_t,
            moves_this_step,
            blocked_this_step,
            active_blocks
        );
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

static void read_double_array(FILE *fp, double *values, int count) {
    for (int i = 0; i < count; ++i) {
        if (fscanf(fp, "%lf", &values[i]) != 1) {
            fprintf(stderr, "failed to read plan number\n");
            exit(2);
        }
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
    memset(&p, 0, sizeof(p));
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
    char tag[64];
    if (fscanf(fp, "%63s", tag) == 1) {
        unsigned long long seed = 0;
        if (strcmp(tag, "NTCA_PAPER_V1") != 0
            || fscanf(fp, "%lf %lf %llu", &p.delta_t, &p.floor_priority, &seed) != 3) {
            fprintf(stderr, "invalid NTCA plan extension\n");
            exit(2);
        }
        p.paper_mode = 1;
        for (int group = 0; group < p.group_count; ++group) {
            int option_count = p.group_offsets[group + 1] - p.group_offsets[group];
            if (option_count > 8) {
                fprintf(stderr, "NTCA paper option group %d exceeds 8 neighbors\n", group);
                exit(2);
            }
        }
        p.seed = (uint64_t)seed;
        p.block_interval = xcalloc((size_t)p.block_count, sizeof(double));
        p.block_is_stair = xcalloc((size_t)p.block_count, sizeof(int));
        p.option_weight = xcalloc((size_t)p.option_count, sizeof(double));
        p.buffer_rate = xcalloc((size_t)p.buffer_count, sizeof(double));
        p.buffer_upstream_block = xcalloc((size_t)p.buffer_count, sizeof(int));
        p.initial_buffer = xcalloc((size_t)p.agent_count, sizeof(int));
        p.initial_from_stair = xcalloc((size_t)p.agent_count, sizeof(int));
        read_double_array(fp, p.block_interval, p.block_count);
        read_array(fp, p.block_is_stair, p.block_count);
        read_double_array(fp, p.option_weight, p.option_count);
        read_double_array(fp, p.buffer_rate, p.buffer_count);
        read_array(fp, p.buffer_upstream_block, p.buffer_count);
        read_array(fp, p.initial_buffer, p.agent_count);
        read_array(fp, p.initial_from_stair, p.agent_count);
        if (p.delta_t <= 0.0) {
            fprintf(stderr, "invalid NTCA delta_t\n");
            exit(2);
        }
    }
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

static uint64_t event_hash(
    const Plan *p,
    int step,
    uint64_t first,
    uint64_t second,
    uint64_t salt
) {
    return mix64(
        p->seed
        ^ ((uint64_t)(step + 1) * 0x9e3779b97f4a7c15ULL)
        ^ ((first + 1ULL) * 0xbf58476d1ce4e5b9ULL)
        ^ ((second + 1ULL) * 0x94d049bb133111ebULL)
        ^ salt
    );
}

static double event_fraction(
    const Plan *p,
    int step,
    uint64_t first,
    uint64_t second,
    uint64_t salt
) {
    return (double)(event_hash(p, step, first, second, salt) >> 11)
        * (1.0 / 9007199254740992.0);
}

static int choose_target_paper(
    const Plan *p,
    const uint8_t *occupied,
    int agent_id,
    int cell,
    int step
) {
    int g0 = p->cell_group_offsets[cell];
    int g1 = p->cell_group_offsets[cell + 1];
    for (int g = g0; g < g1; ++g) {
        int o0 = p->group_offsets[g];
        int o1 = p->group_offsets[g + 1];
        int open_cells[8];
        double open_weights[8];
        int open_count = 0;
        double open_weight_total = 0.0;
#if defined(__GNUC__)
#pragma GCC unroll 8
#endif
        for (int o = o0; o < o1; ++o) {
            int target = p->option_cells[o];
            if (occupied[target] <= 0) {
                double weight = p->option_weight[o];
                open_cells[open_count] = target;
                open_weights[open_count] = weight;
                open_count++;
                if (weight > 0.0) {
                    open_weight_total += weight;
                }
            }
        }
        if (open_count == 0) {
            continue;
        }
        if (open_count == 1) {
            return open_cells[0];
        }
        if (open_weight_total > 0.0) {
            double threshold = event_fraction(
                p,
                step,
                (uint64_t)agent_id,
                (uint64_t)cell,
                0x6d6f7665ULL
            ) * open_weight_total;
            int last_open = open_cells[0];
#if defined(__GNUC__)
#pragma GCC unroll 8
#endif
            for (int index = 0; index < open_count; ++index) {
                double weight = open_weights[index];
                if (weight <= 0.0) {
                    continue;
                }
                last_open = open_cells[index];
                threshold -= weight;
                if (threshold <= 0.0) {
                    return last_open;
                }
            }
            return last_open;
        }
        uint64_t h = event_hash(
            p,
            step,
            (uint64_t)agent_id,
            (uint64_t)cell,
            0x756e69666f726dULL
        );
        int pick = (int)(h % (uint64_t)open_count);
        return open_cells[pick];
    }
    return NO_CELL;
}

static int choose_target_legacy(
    const Plan *p,
    const uint8_t *occupied,
    int agent_id,
    int cell,
    int step
) {
    int g0 = p->cell_group_offsets[cell];
    int g1 = p->cell_group_offsets[cell + 1];
    for (int group = g0; group < g1; ++group) {
        int start = p->group_offsets[group];
        int end = p->group_offsets[group + 1];
        int open_count = 0;
        int first_open = NO_CELL;
        for (int option = start; option < end; ++option) {
            int target = p->option_cells[option];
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
        uint64_t hash = mix64(
            (uint64_t)(agent_id + 1) * 1000003ULL
            ^ (uint64_t)(cell + 11) * 9176ULL
            ^ (uint64_t)(step + 17) * 65537ULL
        );
        int pick = (int)(hash % (uint64_t)open_count);
        for (int option = start; option < end; ++option) {
            int target = p->option_cells[option];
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
    uint8_t *occupied,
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
    uint8_t *occupied,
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
    uint8_t *occupied = xcalloc((size_t)p->cell_count, sizeof(uint8_t));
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
                int target = choose_target_legacy(p, occupied, agent_id, cell, step);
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
    uint8_t *occupied = xcalloc((size_t)p->cell_count, sizeof(uint8_t));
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
                int target = choose_target_legacy(p, occupied, agent_id, cell, step);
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
    uint8_t *occupied,
    int *buffer_occupant,
    int *buffer_cached_count,
    int agent_id,
    int *agent_owner,
    int *block_resident_count,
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
        int block = agent_owner[agent_id];
        if (occupied[cell] > 0) {
            occupied[cell]--;
        }
        agent_cell[agent_id] = NO_CELL;
        agent_owner[agent_id] = NO_CELL;
        if (block >= 0 && block < p->block_count) {
            block_resident_count[block]--;
        }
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
    int block = agent_owner[agent_id];
    agent_owner[agent_id] = NO_CELL;
    if (block >= 0 && block < p->block_count) {
        block_resident_count[block]--;
    }
    buffer_occupant[abs_slot] = agent_id;
    buffer_cached_count[action]++;
    (*buffered)++;
    (*transfers)++;
    return 2;
}

static void append_block_agent(
    int **block_agents,
    int *block_agent_counts,
    int *block_agent_caps,
    int block,
    int agent_id
) {
    if (block_agent_counts[block] >= block_agent_caps[block]) {
        int next_cap = block_agent_caps[block] > 0 ? block_agent_caps[block] * 2 : 64;
        block_agents[block] = xrealloc(block_agents[block], (size_t)next_cap * sizeof(int));
        block_agent_caps[block] = next_cap;
    }
    block_agents[block][block_agent_counts[block]++] = agent_id;
}

static int paper_action_limit(
    const Plan *p,
    int action,
    const unsigned char *block_active,
    const double *capacity_accumulator
) {
    int start = p->buffer_slot_offsets[action];
    int end = p->buffer_slot_offsets[action + 1];
    if (p->buffer_rate[action] >= 0.0) {
        return capacity_accumulator[action] + 1e-12 >= 1.0 ? 1 : 0;
    }
    int upstream = p->buffer_upstream_block[action];
    return upstream >= 0
        && upstream < p->block_count
        && block_active[upstream]
        ? end - start
        : 0;
}

static int pick_cached_slot(
    const Plan *p,
    int action,
    const int *buffer_occupant,
    int step,
    int round
) {
    int start = p->buffer_slot_offsets[action];
    int end = p->buffer_slot_offsets[action + 1];
    int selected = -1;
    uint64_t selected_rank = UINT64_MAX;
    for (int slot = start; slot < end; ++slot) {
        if (buffer_occupant[slot] == NO_CELL) {
            continue;
        }
        uint64_t rank = event_hash(
            p,
            step,
            (uint64_t)action,
            (uint64_t)slot,
            0x636163686564ULL ^ (uint64_t)(round + 1)
        );
        if (selected < 0 || rank < selected_rank || (rank == selected_rank && slot < selected)) {
            selected = slot;
            selected_rank = rank;
        }
    }
    return selected;
}

static int pick_vacant_entry(
    const Plan *p,
    int action,
    const uint8_t *occupied,
    const int *reserved_action,
    int reserved_only,
    int step,
    int round
) {
    int start = p->buffer_slot_offsets[action];
    int end = p->buffer_slot_offsets[action + 1];
    int selected = NO_CELL;
    uint64_t selected_rank = UINT64_MAX;
    for (int slot = start; slot < end; ++slot) {
        int entry = p->buffer_entry_cells[slot];
        if (occupied[entry] > 0) {
            continue;
        }
        int reservation = reserved_action == NULL ? -1 : reserved_action[entry];
        if ((reserved_only && reservation != action) || (!reserved_only && reservation >= 0)) {
            continue;
        }
        uint64_t rank = event_hash(
            p,
            step,
            (uint64_t)action,
            (uint64_t)entry,
            0x766163616e6379ULL ^ (uint64_t)(round + 1)
        );
        if (selected == NO_CELL || rank < selected_rank || (rank == selected_rank && entry < selected)) {
            selected = entry;
            selected_rank = rank;
        }
    }
    return selected;
}

static void reserve_paper_merges(
    const Plan *p,
    const uint8_t *occupied,
    const int *buffer_cached_count,
    int *winner,
    const unsigned char *agent_from_stair,
    const unsigned char *block_active,
    const double *capacity_accumulator,
    int *floor_request,
    int *reserved_action,
    int *merge_cells,
    int *merge_cell_count,
    int step,
    int *merge_conflicts,
    int *merge_floor_wins,
    int *merge_stair_wins
) {
    for (int index = 0; index < *merge_cell_count; ++index) {
        int cell = merge_cells[index];
        floor_request[cell] = -1;
        reserved_action[cell] = -1;
    }
    *merge_cell_count = 0;

    for (int order = 0; order < p->dispatch_count; ++order) {
        int action = p->dispatch_order[order];
        int upstream = p->buffer_upstream_block[action];
        if (upstream >= 0 && upstream < p->block_count && p->block_is_stair[upstream]) {
            continue;
        }
        int cached = buffer_cached_count[action];
        if (cached <= 0) {
            continue;
        }
        int limit = paper_action_limit(p, action, block_active, capacity_accumulator);
        int start = p->buffer_slot_offsets[action];
        int end = p->buffer_slot_offsets[action + 1];
        if (limit > cached) {
            limit = cached;
        }
        for (int round = 0; round < limit; ++round) {
            int selected = NO_CELL;
            uint64_t selected_rank = UINT64_MAX;
            for (int slot = start; slot < end; ++slot) {
                int entry = p->buffer_entry_cells[slot];
                if (occupied[entry] > 0 || floor_request[entry] >= 0) {
                    continue;
                }
                uint64_t rank = event_hash(
                    p,
                    step,
                    (uint64_t)action,
                    (uint64_t)entry,
                    0x666c6f6f72ULL ^ (uint64_t)(round + 1)
                );
                if (selected == NO_CELL || rank < selected_rank || (rank == selected_rank && entry < selected)) {
                    selected = entry;
                    selected_rank = rank;
                }
            }
            if (selected == NO_CELL) {
                break;
            }
            floor_request[selected] = action;
            merge_cells[(*merge_cell_count)++] = selected;
        }
    }

    for (int index = 0; index < *merge_cell_count; ++index) {
        int target = merge_cells[index];
        int action = floor_request[target];
        int agent_id = winner[target];
        if (action < 0 || agent_id < 0 || !agent_from_stair[agent_id]) {
            continue;
        }
        (*merge_conflicts)++;
        double draw = event_fraction(
            p,
            step,
            (uint64_t)action,
            (uint64_t)target,
            0x6d65726765ULL
        );
        if (draw < p->floor_priority) {
            winner[target] = NO_CELL;
            reserved_action[target] = action;
            (*merge_floor_wins)++;
        } else {
            (*merge_stair_wins)++;
        }
    }
}

static int dispatch_buffers_block_owned(
    const Plan *p,
    int *agent_cell,
    uint8_t *occupied,
    int *buffer_occupant,
    int *buffer_cached_count,
    int *buffered_total,
    int **block_agents,
    int *block_agent_counts,
    int *block_agent_caps,
    int *agent_block,
    int *agent_list_block,
    int *block_resident_count,
    const unsigned char *block_active,
    double *capacity_accumulator,
    const int *reserved_action,
    unsigned char *agent_from_stair,
    int step
) {
    int dispatched = 0;
    for (int oi = 0; oi < p->dispatch_count; ++oi) {
        int action = p->dispatch_order[oi];
        if (buffer_cached_count[action] <= 0) {
            continue;
        }
        int start = p->buffer_slot_offsets[action];
        int end = p->buffer_slot_offsets[action + 1];
        int capacity = p->paper_mode
            ? paper_action_limit(p, action, block_active, capacity_accumulator)
            : p->buffer_capacity[action];
        int slot_count = end - start;
        if (capacity > slot_count) {
            capacity = slot_count;
        }
        int action_dispatched = 0;
        while (capacity > 0) {
            int found = -1;
            int entry = NO_CELL;
            if (p->paper_mode) {
                found = pick_cached_slot(p, action, buffer_occupant, step, action_dispatched);
                if (found >= 0) {
                    entry = pick_vacant_entry(
                        p,
                        action,
                        occupied,
                        reserved_action,
                        1,
                        step,
                        action_dispatched
                    );
                    if (entry == NO_CELL) {
                        entry = pick_vacant_entry(
                            p,
                            action,
                            occupied,
                            reserved_action,
                            0,
                            step,
                            action_dispatched
                        );
                    }
                }
            } else {
                for (int s = start; s < end; ++s) {
                    int agent_id = buffer_occupant[s];
                    if (agent_id == NO_CELL) {
                        continue;
                    }
                    int candidate = p->buffer_entry_cells[s];
                    if (occupied[candidate] <= 0) {
                        found = s;
                        entry = candidate;
                        break;
                    }
                }
            }
            if (found < 0 || entry == NO_CELL) {
                break;
            }
            int agent_id = buffer_occupant[found];
            int block = p->cell_block[entry];
            int previous_list_block = agent_list_block[agent_id];
            buffer_occupant[found] = NO_CELL;
            buffer_cached_count[action]--;
            agent_cell[agent_id] = entry;
            agent_block[agent_id] = block;
            block_resident_count[block]++;
            occupied[entry]++;
            (*buffered_total)--;
            dispatched++;
            action_dispatched++;
            capacity--;
            if (p->paper_mode) {
                int upstream = p->buffer_upstream_block[action];
                agent_from_stair[agent_id] = upstream >= 0
                    && upstream < p->block_count
                    && p->block_is_stair[upstream];
            }
            if (previous_list_block != block) {
                append_block_agent(
                    block_agents,
                    block_agent_counts,
                    block_agent_caps,
                    block,
                    agent_id
                );
                agent_list_block[agent_id] = block;
            }
        }
        if (p->paper_mode && action_dispatched > 0 && p->buffer_rate[action] >= 0.0) {
            capacity_accumulator[action] = 0.0;
        }
    }
    return dispatched;
}

static Result run_sim_block_owned(const Plan *p, int threads, FILE *frames) {
    int *agent_cell = xcalloc((size_t)p->agent_count, sizeof(int));
    unsigned char *active = xcalloc((size_t)p->agent_count, sizeof(unsigned char));
    uint8_t *occupied = xcalloc((size_t)p->cell_count, sizeof(uint8_t));
    int *buffer_occupant = xcalloc((size_t)p->slot_total, sizeof(int));
    int *buffer_cached_count = xcalloc(
        (size_t)(p->buffer_count > 0 ? p->buffer_count : 1),
        sizeof(int)
    );
    int *winner = xcalloc((size_t)p->cell_count, sizeof(int));
    int *cell_owner = make_cell_owner(p, threads);
    ThreadStats *phase = xcalloc((size_t)threads, sizeof(ThreadStats));
    int *thread_cell_offsets = xcalloc((size_t)threads + 1, sizeof(int));
    int *touched_targets = xcalloc((size_t)p->cell_count, sizeof(int));
    int *block_owner = xcalloc((size_t)p->block_count, sizeof(int));
    int **block_agents = xcalloc((size_t)p->block_count, sizeof(int *));
    int *block_agent_counts = xcalloc((size_t)p->block_count, sizeof(int));
    int *block_agent_caps = xcalloc((size_t)p->block_count, sizeof(int));
    int *block_resident_count = xcalloc((size_t)p->block_count, sizeof(int));
    int *agent_block = xcalloc((size_t)p->agent_count, sizeof(int));
    int *agent_list_block = xcalloc((size_t)p->agent_count, sizeof(int));
    unsigned char *agent_from_stair = xcalloc((size_t)p->agent_count, sizeof(unsigned char));
    unsigned char *block_active = xcalloc(
        (size_t)(p->block_count > 0 ? p->block_count : 1),
        sizeof(unsigned char)
    );
    double *block_timer = xcalloc(
        (size_t)(p->block_count > 0 ? p->block_count : 1),
        sizeof(double)
    );
    int *block_activations = xcalloc(
        (size_t)(p->block_count > 0 ? p->block_count : 1),
        sizeof(int)
    );
    int *moving_blocks = xcalloc(
        (size_t)(p->block_count > 0 ? p->block_count : 1),
        sizeof(int)
    );
    double *capacity_accumulator = xcalloc(
        (size_t)(p->buffer_count > 0 ? p->buffer_count : 1),
        sizeof(double)
    );
    int *floor_request = xcalloc(
        (size_t)(p->cell_count > 0 ? p->cell_count : 1),
        sizeof(int)
    );
    int *reserved_action = xcalloc(
        (size_t)(p->cell_count > 0 ? p->cell_count : 1),
        sizeof(int)
    );
    int *merge_cells = xcalloc(
        (size_t)(p->cell_count > 0 ? p->cell_count : 1),
        sizeof(int)
    );
    int merge_cell_count = 0;

    for (int i = 0; i < p->slot_total; ++i) {
        buffer_occupant[i] = NO_CELL;
    }
    for (int i = 0; i < p->agent_count; ++i) {
        agent_block[i] = NO_CELL;
        agent_list_block[i] = NO_CELL;
    }
    for (int block = 0; block < p->block_count; ++block) {
        block_owner[block] = NO_CELL;
    }
    for (int i = 0; i < p->cell_count; ++i) {
        winner[i] = NO_CELL;
        floor_request[i] = -1;
        reserved_action[i] = -1;
        thread_cell_offsets[cell_owner[i] + 1]++;
        int block = p->cell_block[i];
        if (block >= 0 && block < p->block_count && block_owner[block] == NO_CELL) {
            block_owner[block] = cell_owner[i];
        }
    }
    for (int t = 1; t <= threads; ++t) {
        thread_cell_offsets[t] += thread_cell_offsets[t - 1];
    }

    int active_total = 0;
    int buffered_total = 0;
    for (int i = 0; i < p->agent_count; ++i) {
        int cell = p->initial_cells[i];
        agent_cell[i] = cell;
        agent_from_stair[i] = p->paper_mode && p->initial_from_stair[i] != 0;
        int initial_buffer = p->paper_mode ? p->initial_buffer[i] : -1;
        active[i] = cell != NO_CELL || initial_buffer >= 0;
        if (cell != NO_CELL) {
            occupied[cell]++;
            active_total++;
            int block = p->cell_block[cell];
            append_block_agent(block_agents, block_agent_counts, block_agent_caps, block, i);
            block_resident_count[block]++;
            agent_block[i] = block;
            agent_list_block[i] = block;
        } else if (initial_buffer >= 0 && initial_buffer < p->buffer_count) {
            int start = p->buffer_slot_offsets[initial_buffer];
            int end = p->buffer_slot_offsets[initial_buffer + 1];
            int slot = -1;
            for (int candidate = start; candidate < end; ++candidate) {
                if (buffer_occupant[candidate] == NO_CELL) {
                    slot = candidate;
                    break;
                }
            }
            if (slot < 0) {
                fprintf(stderr, "initial buffer %d is full\n", initial_buffer);
                exit(2);
            }
            buffer_occupant[slot] = i;
            buffer_cached_count[initial_buffer]++;
            active_total++;
            buffered_total++;
        }
    }

    int transfers = 0;
    int dispatched = 0;
    int max_buffered = buffered_total;
    int total_moves = 0;
    int total_blocked = 0;
    int merge_conflicts = 0;
    int merge_floor_wins = 0;
    int merge_stair_wins = 0;
    int step_merge_conflicts = 0;
    int step_merge_floor_wins = 0;
    int step_merge_stair_wins = 0;
    int active_block_count = p->paper_mode ? 0 : p->block_count;
    int moving_block_count = p->paper_mode ? 0 : p->block_count;
    int steps = 0;
    volatile int stop = active_total <= 0;
    volatile int idle_tick = 0;

    if (!p->paper_mode) {
        for (int block = 0; block < p->block_count; ++block) {
            block_active[block] = 1;
        }
    }

    if (frames != NULL) {
        fprintf(
            frames,
            "# ntca c frames v1 cells=%d agents=%d max_steps=%d blocks=%d\n",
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
    #pragma omp parallel shared(active_total, buffered_total, transfers, dispatched, max_buffered, active_block_count, moving_block_count, steps, stop, idle_tick, barrier)
    {
        int tid = omp_get_thread_num();
        int local_sense = 0;
        int *thread_touched = touched_targets + thread_cell_offsets[tid];
        int touched_count = 0;
        for (int step = 0; step < p->max_steps; ++step) {
            if (stop) {
                break;
            }

            if (p->paper_mode) {
                if (tid == 0) {
                    step_merge_conflicts = 0;
                    step_merge_floor_wins = 0;
                    step_merge_stair_wins = 0;
                    active_block_count = 0;
                    moving_block_count = 0;
                    for (int block = 0; block < p->block_count; ++block) {
                        double timer = block_timer[block] + p->delta_t;
                        if (timer + 1e-12 >= p->block_interval[block]) {
                            block_active[block] = 1;
                            block_activations[block]++;
                            active_block_count++;
                            if (block_resident_count[block] > 0) {
                                moving_blocks[moving_block_count++] = block;
                            }
                            timer = 0.0;
                        } else {
                            block_active[block] = 0;
                        }
                        block_timer[block] = timer;
                    }
                    for (int action = 0; action < p->buffer_count; ++action) {
                        if (p->buffer_rate[action] >= 0.0) {
                            capacity_accumulator[action] += p->buffer_rate[action] * p->delta_t;
                        }
                    }
                    idle_tick = moving_block_count == 0;
                    if (idle_tick) {
                        for (int action = 0; action < p->buffer_count; ++action) {
                            if (buffer_cached_count[action] <= 0) {
                                continue;
                            }
                            int upstream = p->buffer_upstream_block[action];
                            int can_dispatch = p->buffer_rate[action] >= 0.0
                                ? capacity_accumulator[action] + 1e-12 >= 1.0
                                : upstream >= 0
                                    && upstream < p->block_count
                                    && block_active[upstream];
                            if (can_dispatch) {
                                idle_tick = 0;
                                break;
                            }
                        }
                    }
                }
                spin_barrier_wait(&barrier, &local_sense);
                if (idle_tick) {
                    if (tid == 0) {
                        steps++;
                        if (frames != NULL) {
                            double frame_t0 = now_seconds();
                            write_frame(
                                frames,
                                p,
                                steps,
                                active_total,
                                buffered_total,
                                0,
                                0,
                                0,
                                0,
                                0,
                                active_block_count,
                                occupied
                            );
                            frame_seconds += now_seconds() - frame_t0;
                        }
                    }
                    spin_barrier_wait(&barrier, &local_sense);
                    continue;
                }
            }

            phase[tid].exits = 0;
            phase[tid].buffered = 0;
            phase[tid].transfers = 0;
            phase[tid].moved = 0;
            phase[tid].blocked = 0;

            int work_block_count = p->paper_mode ? moving_block_count : p->block_count;
            for (int work_index = 0; work_index < work_block_count; ++work_index) {
                int block = p->paper_mode ? moving_blocks[work_index] : work_index;
                if (block_owner[block] != tid) {
                    continue;
                }
                int compacted_count = 0;
                int agent_count = block_agent_counts[block];
                int *agents = block_agents[block];
                for (int index = 0; index < agent_count; ++index) {
                    int agent_id = agents[index];
                    if (agent_block[agent_id] == block) {
                        agents[compacted_count++] = agent_id;
                    } else if (agent_list_block[agent_id] == block) {
                        agent_list_block[agent_id] = NO_CELL;
                    }
                }
                block_agent_counts[block] = compacted_count;
                for (int index = 0; index < compacted_count; ++index) {
                    int agent_id = agents[index];
                    int cell = agent_cell[agent_id];
                    if (!active[agent_id] || cell == NO_CELL || p->cell_block[cell] != block) {
                        continue;
                    }
                    apply_owned_action(
                        p,
                        agent_cell,
                        active,
                        occupied,
                        buffer_occupant,
                        buffer_cached_count,
                        agent_id,
                        agent_block,
                        block_resident_count,
                        &phase[tid].exits,
                        &phase[tid].buffered,
                        &phase[tid].transfers
                    );
                }
            }

            if (p->paper_mode) {
                spin_barrier_wait(&barrier, &local_sense);
            }

            for (int index = 0; index < touched_count; ++index) {
                winner[thread_touched[index]] = NO_CELL;
            }
            touched_count = 0;

            for (int work_index = 0; work_index < work_block_count; ++work_index) {
                int block = p->paper_mode ? moving_blocks[work_index] : work_index;
                if (block_owner[block] != tid) {
                    continue;
                }
                int agent_count = block_agent_counts[block];
                int *agents = block_agents[block];
                for (int index = 0; index < agent_count; ++index) {
                    int agent_id = agents[index];
                    int cell = agent_cell[agent_id];
                    if (!active[agent_id] || cell == NO_CELL || agent_block[agent_id] != block) {
                        continue;
                    }
                    int target = p->paper_mode
                        ? choose_target_paper(p, occupied, agent_id, cell, step)
                        : choose_target_legacy(p, occupied, agent_id, cell, step);
                    if (target == NO_CELL) {
                        phase[tid].blocked++;
                        continue;
                    }
                    if (cell_owner[target] != tid) {
                        continue;
                    }
                    int current = winner[target];
                    if (current == NO_CELL) {
                        thread_touched[touched_count++] = target;
                        winner[target] = agent_id;
                    } else if (agent_id < current) {
                        winner[target] = agent_id;
                    }
                }
            }

            if (p->paper_mode) {
                spin_barrier_wait(&barrier, &local_sense);
                if (tid == 0) {
                    reserve_paper_merges(
                        p,
                        occupied,
                        buffer_cached_count,
                        winner,
                        agent_from_stair,
                        block_active,
                        capacity_accumulator,
                        floor_request,
                        reserved_action,
                        merge_cells,
                        &merge_cell_count,
                        step,
                        &step_merge_conflicts,
                        &step_merge_floor_wins,
                        &step_merge_stair_wins
                    );
                }
                spin_barrier_wait(&barrier, &local_sense);
            }

            for (int index = 0; index < touched_count; ++index) {
                int target = thread_touched[index];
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
                phase[tid].moved++;
                apply_owned_action(
                    p,
                    agent_cell,
                    active,
                    occupied,
                    buffer_occupant,
                    buffer_cached_count,
                    agent_id,
                    agent_block,
                    block_resident_count,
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
                int step_moves = 0;
                int step_blocked = step_merge_floor_wins;
                for (int t = 0; t < threads; ++t) {
                    exits += phase[t].exits;
                    buffered += phase[t].buffered;
                    step_transfers += phase[t].transfers;
                    step_moves += phase[t].moved;
                    step_blocked += phase[t].blocked;
                }
                active_total -= exits;
                buffered_total += buffered;
                transfers += step_transfers;
                total_moves += step_moves;
                total_blocked += step_blocked;
                merge_conflicts += step_merge_conflicts;
                merge_floor_wins += step_merge_floor_wins;
                merge_stair_wins += step_merge_stair_wins;

                int step_dispatched = dispatch_buffers_block_owned(
                    p,
                    agent_cell,
                    occupied,
                    buffer_occupant,
                    buffer_cached_count,
                    &buffered_total,
                    block_agents,
                    block_agent_counts,
                    block_agent_caps,
                    agent_block,
                    agent_list_block,
                    block_resident_count,
                    block_active,
                    capacity_accumulator,
                    p->paper_mode ? reserved_action : NULL,
                    agent_from_stair,
                    step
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
                        step_moves,
                        step_blocked,
                        active_block_count,
                        occupied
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
        if (p->paper_mode) {
            fprintf(
                frames,
                "paper_summary %.17g %.17g %.17g %llu %d %d %d %d %d %d",
                p->delta_t,
                (double)r.steps * p->delta_t,
                r.evac_time >= 0 ? (double)r.evac_time * p->delta_t : -1.0,
                (unsigned long long)p->seed,
                total_moves,
                total_blocked,
                merge_conflicts,
                merge_floor_wins,
                merge_stair_wins,
                p->block_count
            );
            for (int block = 0; block < p->block_count; ++block) {
                fprintf(frames, " %d", block_activations[block]);
            }
            fprintf(frames, " %d", p->buffer_count);
            for (int action = 0; action < p->buffer_count; ++action) {
                fprintf(frames, " %.17g", capacity_accumulator[action]);
            }
            fputc('\n', frames);
        }
        fflush(frames);
    }

    free(agent_cell);
    free(active);
    free(occupied);
    free(buffer_occupant);
    free(buffer_cached_count);
    free(winner);
    free(cell_owner);
    free(phase);
    free(thread_cell_offsets);
    free(touched_targets);
    free(block_owner);
    for (int block = 0; block < p->block_count; ++block) {
        free(block_agents[block]);
    }
    free(block_agents);
    free(block_agent_counts);
    free(block_agent_caps);
    free(block_resident_count);
    free(agent_block);
    free(agent_list_block);
    free(agent_from_stair);
    free(block_active);
    free(block_timer);
    free(block_activations);
    free(moving_blocks);
    free(capacity_accumulator);
    free(floor_request);
    free(reserved_action);
    free(merge_cells);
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
