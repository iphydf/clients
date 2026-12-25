// Logs every touch of the app that loads this library, and what the recognisers
// and the views make of it. DYLD_INSERT_LIBRARIES loads it in a simulator.
#import <UIKit/UIKit.h>
#import <objc/runtime.h>
#import <os/log.h>

static void say(NSString *text)
{
    os_log(OS_LOG_DEFAULT, "touches: %{public}@", text);
}

// Give the class another version of a method. It gets the one from before.
static void change(Class class, SEL name, id (^with)(IMP old))
{
    Method method = class_getInstanceMethod(class, name);
    if (!method) {
        say([NSString stringWithFormat:@"%@ has no %@", class, NSStringFromSelector(name)]);
        return;
    }
    class_replaceMethod(class, name, imp_implementationWithBlock(with(method_getImplementation(method))),
        method_getTypeEncoding(method));
}

static NSString *recognisers(UIView *view)
{
    NSMutableString *text = [NSMutableString string];
    for (; view; view = view.superview) {
        for (UIGestureRecognizer *one in view.gestureRecognizers) {
            [text appendFormat:@" [%@ %p on %@: %ld%@]", one.class, one, view.class, (long)one.state,
                  one.enabled ? @"" : @" off"];
        }
    }
    return text;
}

static void watchTouches(Class class)
{
    for (NSString *name in @[ @"touchesBegan:withEvent:", @"touchesMoved:withEvent:", @"touchesEnded:withEvent:",
             @"touchesCancelled:withEvent:" ]) {
        SEL selector = NSSelectorFromString(name);
        change(class, selector, ^id(IMP old) {
            return ^(id object, NSSet<UITouch *> *touches, UIEvent *event) {
                say([NSString stringWithFormat:@"%@ %p gets %@", [object class], object, name]);
                ((void (*)(id, SEL, NSSet<UITouch *> *, UIEvent *))old)(object, selector, touches, event);
            };
        });
    }
}

static void watch(void)
{
    change(UIWindow.class, @selector(sendEvent:), ^id(IMP old) {
        return ^(UIWindow *window, UIEvent *event) {
            NSSet<UITouch *> *touches = event.type == UIEventTypeTouches ? [event touchesForWindow:window] : nil;
            UITouch *touch = touches.anyObject;
            UIView *view = touch.view;
            if (touch) {
                say([NSString stringWithFormat:@"%@ gets phase %ld after %.0f ms, on %@ %p", window.class,
                              (long)touch.phase, 1000 * (NSProcessInfo.processInfo.systemUptime - touch.timestamp),
                              view.class, view]);
            }
            ((void (*)(id, SEL, UIEvent *))old)(window, @selector(sendEvent:), event);
            if (touch) {
                say([NSString stringWithFormat:@"then:%@", recognisers(view ?: touch.view)]);
            }
        };
    });
    change(UIGestureRecognizer.class, @selector(setState:), ^id(IMP old) {
        return ^(UIGestureRecognizer *one, NSInteger state) {
            say([NSString stringWithFormat:@"%@ %p on %@ goes from %ld to %ld", one.class, one, one.view.class,
                          (long)one.state, (long)state]);
            ((void (*)(id, SEL, NSInteger))old)(one, @selector(setState:), state);
        };
    });
    watchTouches(UITapGestureRecognizer.class);
    watchTouches(NSClassFromString(@"HatterNode"));
    say(@"watching");
}

__attribute__((constructor)) static void start(void)
{
    // The classes of the app are there when its main loop starts.
    dispatch_async(dispatch_get_main_queue(), ^{ watch(); });
}
