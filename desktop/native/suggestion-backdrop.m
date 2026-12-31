#import <AppKit/AppKit.h>
#include <node_api.h>
#include <math.h>
#include <string.h>

// The effect lives behind Chromium in the same window. AppKit composites
// other applications live, without a second screen capture or a timer.
@interface GlanceBackdrop : NSView
@end

@implementation GlanceBackdrop
- (NSView *)hitTest:(NSPoint)point { return nil; }

- (instancetype)initWithFrame:(NSRect)frame {
  self = [super initWithFrame:frame];
  if (!self) return nil;
  NSView *surface = nil;
#if __MAC_OS_X_VERSION_MAX_ALLOWED >= 260000
  if (@available(macOS 26.0, *)) {
    NSGlassEffectView *glass = [[NSGlassEffectView alloc] initWithFrame:self.bounds];
    glass.style = NSGlassEffectViewStyleRegular;
    glass.cornerRadius = 20;
    glass.contentView = [[NSView alloc] initWithFrame:self.bounds];
    surface = glass;
  }
#endif
  if (!surface) {
    NSVisualEffectView *material = [[NSVisualEffectView alloc] initWithFrame:self.bounds];
    material.blendingMode = NSVisualEffectBlendingModeBehindWindow;
    material.state = NSVisualEffectStateActive;
    material.material = NSVisualEffectMaterialUnderWindowBackground;
    material.wantsLayer = YES;
    material.layer.cornerRadius = 20;
    material.layer.masksToBounds = YES;
    surface = material;
  }
  surface.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
  [self addSubview:surface];
  return self;
}
@end

static napi_value Update(napi_env env, napi_callback_info info) {
  napi_value result, args[6];
  size_t argc = 6, length = 0;
  void *bytes = NULL, *handle = NULL;
  double box[4];
  bool light = false;
  napi_get_boolean(env, false, &result);
  if (![NSThread isMainThread] ||
      napi_get_cb_info(env, info, &argc, args, NULL, NULL) != napi_ok || argc != 6 ||
      napi_get_buffer_info(env, args[0], &bytes, &length) != napi_ok ||
      !bytes || length != sizeof(handle)) return result;
  for (int i = 0; i < 4; i++) {
    if (napi_get_value_double(env, args[i+1], &box[i]) != napi_ok || !isfinite(box[i]))
      return result;
  }
  if (napi_get_value_bool(env, args[5], &light) != napi_ok) return result;
  memcpy(&handle, bytes, sizeof(handle));

  // Compare against live AppKit views instead of dereferencing a raw pointer.
  NSView *host = nil;
  for (NSWindow *window in NSApp.windows) {
    if ((__bridge void *)window.contentView == handle) {
      host = window.contentView;
      break;
    }
  }
  if (!host) return result;
  GlanceBackdrop *view = nil;
  for (NSView *child in host.subviews) {
    if ([child isKindOfClass:GlanceBackdrop.class]) {
      view = (GlanceBackdrop *)child;
      break;
    }
  }
  if (box[2] <= 0 || box[3] <= 0) {
    [view removeFromSuperview];
    return result;
  }
  if (box[2] > NSWidth(host.bounds) + 1 || box[3] > NSHeight(host.bounds) + 1)
    return result;
  CGFloat y = host.isFlipped ? box[1] : NSHeight(host.bounds) - box[1] - box[3];
  NSRect frame = NSMakeRect(box[0], y, box[2], box[3]);
  if (!view) {
    view = [[GlanceBackdrop alloc] initWithFrame:frame];
    view.autoresizingMask = host.isFlipped ? NSViewMaxYMargin : NSViewMinYMargin;
    [host addSubview:view positioned:NSWindowBelow relativeTo:nil];
  }
  view.frame = frame;
  view.appearance = [NSAppearance appearanceNamed:light ? NSAppearanceNameAqua : NSAppearanceNameDarkAqua];
  napi_get_boolean(env, true, &result);
  return result;
}

NAPI_MODULE_INIT() {
  napi_value update;
  napi_create_function(env, "update", NAPI_AUTO_LENGTH, Update, NULL, &update);
  napi_set_named_property(env, exports, "update", update);
  return exports;
}
