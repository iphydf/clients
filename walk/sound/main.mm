/*
 * Check the sound of calls and the types of files of Hatter in a simulator. In a call, the
 * engine should record about 50 frames a second and play what it gets, also after the user
 * changes the speaker, and in the next call. Sound COUNT SEED makes that many short calls.
 */
#import <UIKit/UIKit.h>
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>

#include "CallAudioBridgeIOS.mm"

extern "C" void call_audio_register_impl(const CallAudioBridge *) {}

namespace {
std::atomic<int> changes, frames;

void heard(const int16_t *, int) { ++frames; }

/* Play a tone for some seconds, and check that we also record. */
bool talk(const char *what, int seconds)
{
    const int before = frames;
    std::vector<int16_t> tone(960);
    for (size_t i = 0; i < tone.size(); ++i) {
        tone[i] = int16_t(3000 * std::sin(2 * M_PI * 440 * double(i) / 48000));
    }
    int waiting = 0;
    for (int i = 0; i < 50 * seconds; ++i) {
        waiting = ios_call_audio_play(48000, 1, tone.data(), int(tone.size()));
        [NSThread sleepForTimeInterval:0.02];
    }
    const int recorded = frames - before;
    const bool good = recorded >= 40 * (seconds - 1) && waiting < 300;
    printf("%s %s: %d frames in %d s, %d ms still to play, %d changes so far\n", good ? "ok    " : "FAILED", what, recorded, seconds,
           waiting, int(changes));
    return good;
}

int run()
{
    for (NSString *mime in @[ @"*/*", @"text/plain", @"application/octet-stream" ]) {
        UTType *type = [UTType typeWithMIMEType:mime];
        printf("       %s is %s, declared: %d\n", mime.UTF8String, type.identifier.UTF8String, type.declared);
    }
    setup_ios_call_audio_bridge();
    [NSNotificationCenter.defaultCenter addObserverForName:AVAudioEngineConfigurationChangeNotification
                                                    object:nil
                                                     queue:nil
                                                usingBlock:^(NSNotification *) { ++changes; }];
    ios_call_audio_tone(2);
    [NSThread sleepForTimeInterval:2];
    ios_call_audio_start(48000, 960, 0, heard, nullptr);
    ios_call_audio_tone(0);
    bool good = talk("a call", 5);
    ios_call_audio_route(CALL_AUDIO_SPEAKER);
    good &= talk("with the speaker", 4);
    ios_call_audio_route(CALL_AUDIO_EARPIECE);
    good &= talk("without it", 4);
    ios_call_audio_stop();
    ios_call_audio_start(48000, 960, 1, heard, nullptr);
    good &= talk("the next call", 5);
    ios_call_audio_stop();
    return good ? 0 : 1;
}

/* Make many calls that end at any time, to see if one of them crashes. */
int storm(int count, unsigned seed)
{
    setup_ios_call_audio_bridge();
    [NSNotificationCenter.defaultCenter addObserverForName:AVAudioEngineConfigurationChangeNotification
                                                    object:nil
                                                     queue:nil
                                                usingBlock:^(NSNotification *) { ++changes; }];
    srandom(seed);
    int quiet = 0;
    for (int call = 1; call <= count; ++call) {
        const bool ring = random() % 3 == 0;
        const double seconds = double(random() % 3000) / 1000;
        if (ring) {
            ios_call_audio_tone(1 + int(random() % 2));
            [NSThread sleepForTimeInterval:double(random() % 1000) / 1000];
        }
        const int before = frames, changed = changes;
        ios_call_audio_start(48000, 960, int(random() % 2), heard, nullptr);
        ios_call_audio_tone(0);
        std::vector<int16_t> silence(960);
        for (int i = 0; i < int(50 * seconds); ++i) {
            ios_call_audio_play(48000, 1, silence.data(), int(silence.size()));
            [NSThread sleepForTimeInterval:0.02];
        }
        if (random() % 4 == 0) {
            ios_call_audio_route(int(random() % 2));
        }
        ios_call_audio_stop();
        const int recorded = frames - before;
        // On a busy Mac, the simulator's sound card sometimes never starts.
        quiet += seconds > 2 && recorded < 10 * seconds;
        printf("       call %d: %.1f s%s, %d frames, %d changes\n", call, seconds, ring ? " after ringing" : "", recorded, int(changes) - changed);
    }
    printf("%s %d calls with seed %u, %d of them quiet\n", quiet ? "FAILED" : "ok    ", count, seed, quiet);
    return quiet ? 1 : 0;
}
} // namespace

static int g_count;
static unsigned g_seed;

@interface Delegate : UIResponder <UIApplicationDelegate>
@end

@implementation Delegate
- (BOOL)application:(UIApplication *)application didFinishLaunchingWithOptions:(NSDictionary *)options
{
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        [NSThread sleepForTimeInterval:1];
        exit(g_count ? storm(g_count, g_seed) : run());
    });
    return YES;
}
@end

int main(int argc, char *argv[])
{
    setvbuf(stdout, nullptr, _IOLBF, 0);
    g_count = argc > 2 ? atoi(argv[1]) : 0;
    g_seed = argc > 2 ? unsigned(atoi(argv[2])) : 0;
    @autoreleasepool {
        return UIApplicationMain(argc, argv, nil, NSStringFromClass(Delegate.class));
    }
}
