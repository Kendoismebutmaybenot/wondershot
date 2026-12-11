#include <assert.h>
#include "wonder_actor_ticks.h"

int main(void) {
    WonderActorTicks s = {0};
    const int caps[] = {90, 120, 137, 144, 165, 180, 240, 750, 1000};
    for (uint32_t kind=0; kind<3; ++kind) {
        for (int k=0; k<9; ++k) {
            const int fps = caps[k];
            wonder_actor_ticks_reset(&s, 8, kind);
            uint32_t n=0;
            for (int i=0; i<fps*10; ++i) {
                uint32_t count = wonder_actor_ticks(&s, 8, kind, 60.0f/fps, 0, 1);
                assert(count <= 1);
                n+=count;
            }
            assert(n == 600);
        }
    }
    wonder_actor_ticks_reset(&s, 8, 0);
    assert(wonder_actor_ticks(&s, 8, 0, .75f, 1, 1) == 0);
    assert(wonder_actor_ticks(&s, 8, 1, .25f, 0, 1) == 0); /* other kind */
    assert(wonder_actor_ticks(&s, 9, 0, .25f, 0, 1) == 0); /* other actor */
    assert(wonder_actor_ticks(&s, 8, 0, 0.0f, 0, 1) == 0); /* paused */
    assert(wonder_actor_ticks(&s, 8, 0, .25f, 0, 1) == 1);
    assert(wonder_actor_ticks(&s, 8, 0, .75f, 1, 1) == 0);
    wonder_actor_ticks_reset(&s, 8, 0);
    assert(wonder_actor_ticks(&s, 8, 0, .25f, 0, 1) == 0);
    assert(wonder_actor_ticks(&s, 8, 0, .75f, 1, 0) == 1); /* stock path */
    assert(wonder_actor_ticks(&s, 8, 0, .25f, 0, 1) == 0);
    assert(wonder_actor_ticks(&s, 8, 0, 1.0f, 1, 0) == 1);
    assert(wonder_actor_ticks(&s, 8, 0, 2.0f, 2, 0) == 2);
    return 0;
}
