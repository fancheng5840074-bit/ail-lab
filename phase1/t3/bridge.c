/* Local CPU only. llama.cpp b13712 owns tokenization, attention and both heads.
 * Supply only complete independent sequences or continuations of a shared,
 * explicitly checked token prefix. No decoding or network service is needed. */
#include "llama.h"
#include <stdlib.h>
#include <string.h>

#define API __declspec(dllexport)

static void log_model(enum ggml_log_level level, const char *text, void *unused) {
    (void)unused;
    if (level == GGML_LOG_LEVEL_ERROR || level == GGML_LOG_LEVEL_WARN) fputs(text, stderr);
}

struct engine {
    struct llama_model *model;
    struct llama_context *ctx;
    struct llama_batch_ext *batch;
    int width, limit, slots;
};

API void ail_close(struct engine *e) {
    if (!e) return;
    if (e->batch) llama_batch_ext_free(e->batch);
    if (e->ctx) llama_free(e->ctx);
    if (e->model) llama_model_free(e->model);
    free(e);
}

API struct engine *ail_open(const char *folder, const char *path, int rank,
                            int threads, int limit, int slots, int flash) {
    static int ready = 0;
    if (!ready) {
        llama_log_set(log_model, NULL);
        ggml_backend_load_all_from_path(folder);
        llama_backend_init();
        ready = 1;
    }
    struct engine *e = calloc(1, sizeof(*e));
    if (!e) return NULL;
    struct llama_model_params mp = llama_model_default_params();
    mp.n_gpu_layers = 0;
    e->model = llama_model_load_from_file(path, mp);
    if (!e->model) goto fail;
    e->limit = limit;
    e->slots = slots;
    e->width = rank ? (int)llama_model_n_cls_out(e->model) : llama_model_n_embd_out(e->model);
    if (e->width != (rank ? 2 : 4096)) goto fail;

    struct llama_context_params cp = llama_context_default_params();
    cp.n_ctx = cp.n_batch = cp.n_ubatch = limit;
    cp.n_seq_max = slots;
    cp.kv_unified = true;
    cp.n_threads = cp.n_threads_batch = threads;
    cp.embeddings = true;
    cp.pooling_type = rank ? LLAMA_POOLING_TYPE_RANK : LLAMA_POOLING_TYPE_LAST;
    cp.attention_type = LLAMA_ATTENTION_TYPE_CAUSAL;
    cp.flash_attn_type = flash;
    cp.offload_kqv = cp.op_offload = false;
    e->ctx = llama_init_from_model(e->model, cp);
    if (!e->ctx || llama_pooling_type(e->ctx) != cp.pooling_type) goto fail;
    e->batch = llama_batch_ext_init(e->ctx);
    if (!e->batch) goto fail;
    return e;
fail:
    ail_close(e);
    return NULL;
}

API const char *ail_label(struct engine *e, int i) {
    return llama_model_cls_label(e->model, i);
}

API int ail_tokens(struct engine *e, const char *s, int n, int32_t *tokens, int cap) {
    return llama_tokenize(llama_model_get_vocab(e->model), s, n, tokens, cap, false, true);
}

API int ail_eval(struct engine *e, int base, int n_seq, const int32_t *lengths,
                 const int32_t *ids, float *output) {
    if (base < 0 || base >= e->limit || n_seq < 1 || n_seq > e->slots) return -1;
    llama_memory_t mem = llama_get_memory(e->ctx);
    if (!base) {
        llama_memory_clear(mem, false);
    } else {
        if (llama_memory_seq_pos_max(mem, 0) < base - 1) return -2;
        llama_memory_seq_keep(mem, 0);
        if (!llama_memory_seq_rm(mem, 0, base, -1)) return -3;
        for (int s = 1; s < n_seq; ++s) llama_memory_seq_cp(mem, 0, s, 0, base);
    }
    llama_batch_ext_clear(e->batch);
    int count = 0;
    for (int s = 0; s < n_seq; ++s) {
        if (lengths[s] < 1 || lengths[s] > e->limit - base - count) return -4;
        for (int j = 0; j < lengths[s]; ++j) {
            int idx = llama_batch_ext_add_token(e->batch, s, ids[count++]);
            llama_pos pos = base + j;
            if (idx < 0 || !llama_batch_ext_set_pos(e->batch, idx, &pos)
                        || !llama_batch_ext_set_output_embd(e->batch, idx, true)) return -5;
        }
    }
    int status = llama_process(e->ctx, LLAMA_PROCESS_TYPE_DECODE, e->batch);
    if (status) return 100 + status;
    for (int s = 0; s < n_seq; ++s) {
        const float *v = llama_get_embeddings_seq(e->ctx, s);
        if (!v) return -6;
        memcpy(output + e->width * s, v, e->width * sizeof(float));
    }
    return 0;
}
