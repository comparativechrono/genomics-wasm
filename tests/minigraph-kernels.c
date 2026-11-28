/* Exercise the actual upstream static extension functions, not copied kernels.
 * Unused functions are removed by linker section GC. */
#include "miniwfa.c"
#include "gfa-ed.c"

int main(void)
{
    char target_storage[1040], query_storage[1040];
    unsigned tested = 0;
    for (int offset = 0; offset < 8; ++offset) {
        char *target = target_storage + offset;
        char *query = query_storage + ((offset + 3) & 7);
        for (int length = 1; length <= 1024; ++length) {
            for (int mismatch = 0; mismatch <= length; ++mismatch) {
                memset(target, 'A', length);
                memset(query, 'A', length);
                /* miniwfa pads both strings with distinct sentinel bytes. */
                memset(target + length, 'X', 8);
                memset(query + length, 'Y', 8);
                if (mismatch < length) query[mismatch] = 'C';
                int linear = wf_extend1_padded(target, query, -1, 0);
                int graph = gwf_extend1(0, -1, length, target, length, query);
                /* Both APIs return the last equal base's index. */
                if (linear != mismatch - 1 || graph != mismatch - 1) {
                    printf("FAIL offset=%d length=%d mismatch=%d linear=%d graph=%d expected=%d\n",
                           offset, length, mismatch, linear, graph, mismatch - 1);
                    return 1;
                }
                ++tested;
            }
        }
    }
    printf("%u extension cases passed for each kernel\n", tested);
    return 0;
}
