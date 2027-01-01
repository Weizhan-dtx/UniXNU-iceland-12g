// PadKeyboard: Liquid Glass touch virtual keyboard for OPD2513 macOS 27.
// - Bottom-centered, full-width proportional Mac layout, draggable header.
// - Non-activating NSPanel: never steals keyboard focus from target field (works in password fields).
// - Real ANSI virtual keycodes + modifier flags via CGEventPost.
// - Liquid Glass material (NSVisualEffectView) + clean rounded translucent keycaps, no red block buttons.
#import <Cocoa/Cocoa.h>
#import <Carbon/Carbon.h>
#import <ApplicationServices/ApplicationServices.h>

static const CGFloat kKbW = 1520.0;
static const int kKbHDummy = 0;
static CGFloat kKbH = 352.0;
static const CGFloat kMargin = 13.0;

@interface KbPanel : NSPanel
@end
@implementation KbPanel
- (BOOL)canBecomeKeyWindow  { return NO; }
- (BOOL)canBecomeMainWindow { return NO; }
@end

@interface KbHeaderView : NSView
@end
@implementation KbHeaderView
- (void)mouseDown:(NSEvent *)event {
    [self.window performWindowDragWithEvent:event];
}
@end

@interface KbKeyView : NSView
@property (nonatomic, copy) NSString *title;
@property (nonatomic, strong) NSColor *baseColor;
@property (nonatomic, strong) NSColor *textColor;
@property (nonatomic, assign) BOOL toggleOn;
@property (nonatomic, copy) void (^onTap)(void);
@property (nonatomic, assign) BOOL pressed;
@property (nonatomic, assign) CGFloat fontSize;
@end

@implementation KbKeyView
- (instancetype)initWithFrame:(NSRect)frame {
    self = [super initWithFrame:frame];
    if (self) {
        self.wantsLayer = YES;
        _baseColor = [NSColor colorWithWhite:1.0 alpha:0.22];
        _textColor = [NSColor colorWithWhite:1.0 alpha:0.96];
        _title = @"";
        _fontSize = 17.0;
        self.layer.cornerRadius = 8.5;
        self.layer.masksToBounds = YES;
    }
    return self;
}
- (void)setTitle:(NSString *)t {
    _title = [t copy] ?: @"";
    [self setNeedsDisplay:YES];
}
- (void)setBaseColor:(NSColor *)c {
    _baseColor = c;
    [self setNeedsDisplay:YES];
}
- (void)setToggleOn:(BOOL)v {
    _toggleOn = v;
    [self setNeedsDisplay:YES];
}
- (void)setPressed:(BOOL)v {
    _pressed = v;
    [self setNeedsDisplay:YES];
}
- (void)drawRect:(NSRect)dirtyRect {
    (void)dirtyRect;
    NSColor *bg = self.baseColor ?: [NSColor colorWithWhite:1.0 alpha:0.22];
    if (self.toggleOn) {
        bg = [NSColor colorWithRed:0.22 green:0.54 blue:0.98 alpha:0.92];
    } else if (self.pressed) {
        // Brighten translucent keycap on press for crisp tactile feedback
        CGFloat r = 1, g = 1, b = 1, a = 0.45;
        [bg getRed:&r green:&g blue:&b alpha:&a];
        bg = [NSColor colorWithRed:r green:g blue:b alpha:MIN(1.0, a + 0.24)];
    }
    [bg setFill];
    NSBezierPath *bp = [NSBezierPath bezierPathWithRoundedRect:self.bounds xRadius:8.5 yRadius:8.5];
    [bp fill];

    CGFloat fs = self.fontSize;
    if (fs <= 0) fs = (self.title.length > 4 ? 12.0 : 17.0);
    NSDictionary *attr = @{
        NSFontAttributeName: [NSFont systemFontOfSize:fs weight:NSFontWeightMedium],
        NSForegroundColorAttributeName: self.textColor ?: [NSColor whiteColor]
    };
    NSSize sz = [self.title sizeWithAttributes:attr];
    [self.title drawAtPoint:NSMakePoint(NSMidX(self.bounds) - sz.width * 0.5, NSMidY(self.bounds) - sz.height * 0.5) withAttributes:attr];
}
- (void)mouseDown:(NSEvent *)e {
    (void)e;
    self.pressed = YES;
    if (self.onTap) self.onTap();
    [self setNeedsDisplay:YES];
}
- (void)mouseUp:(NSEvent *)e { (void)e; self.pressed = NO; [self setNeedsDisplay:YES]; }
@end

@interface KbController : NSObject <NSApplicationDelegate>
@property (strong) KbPanel *panel;
@property (strong) NSStatusItem *statusItem;
@property (strong) NSView *keysContainer;
@property (strong) KbKeyView *langKeyView;
@property (strong) KbKeyView *topLangView;
@property (strong) NSTimer *focusTimer;
@property (assign) CGEventSourceRef eventSource;
@property (assign) BOOL shiftLatch;
@property (assign) BOOL capsOn;
@property (assign) BOOL ctrlLatch;
@property (assign) BOOL optLatch;
@property (assign) BOOL cmdLatch;
@property (assign) NSInteger page; // 0 = ABC, 1 = 123, 2 = #+=
@property (assign) NSTimeInterval manualHideUntil;
@property (assign) BOOL userMoved;
@end

@implementation KbController

- (CGEventFlags)currentFlags {
    CGEventFlags f = 0;
    if (self.shiftLatch) f |= kCGEventFlagMaskShift;
    if (self.ctrlLatch) f |= kCGEventFlagMaskControl;
    if (self.optLatch) f |= kCGEventFlagMaskAlternate;
    if (self.cmdLatch) f |= kCGEventFlagMaskCommand;
    return f;
}

- (void)postKey:(CGKeyCode)code flags:(CGEventFlags)flags {
    if (!self.eventSource) self.eventSource = CGEventSourceCreate(kCGEventSourceStateCombinedSessionState);
    CGEventRef down = CGEventCreateKeyboardEvent(self.eventSource, code, true);
    CGEventRef up   = CGEventCreateKeyboardEvent(self.eventSource, code, false);
    if (down) { CGEventSetFlags(down, flags); CGEventPost(kCGHIDEventTap, down); }
    if (up)   { CGEventSetFlags(up, flags);   CGEventPost(kCGHIDEventTap, up); }
    if (down) CFRelease(down);
    if (up)   CFRelease(up);
}

- (BOOL)charToBaseCode:(unichar)lc code:(CGKeyCode *)outCode shift:(BOOL *)outShift {
    struct Pair { unichar ch; CGKeyCode code; BOOL sh; };
    static const struct Pair table[] = {
        {'a',0,0},{'s',1,0},{'d',2,0},{'f',3,0},{'h',4,0},{'g',5,0},{'z',6,0},{'x',7,0},{'c',8,0},{'v',9,0},
        {'b',11,0},{'q',12,0},{'w',13,0},{'e',14,0},{'r',15,0},{'y',16,0},{'t',17,0},
        {'1',18,0},{'2',19,0},{'3',20,0},{'4',21,0},{'6',22,0},{'5',23,0},{'=',24,0},{'9',25,0},{'7',26,0},
        {'-',27,0},{'8',28,0},{'0',29,0},{']',30,0},{'o',31,0},{'u',32,0},{'[',33,0},{'i',34,0},{'p',35,0},
        {'l',37,0},{'j',38,0},{'\'',39,0},{'k',40,0},{';',41,0},{'\\',42,0},{',',43,0},{'/',44,0},{'n',45,0},
        {'m',46,0},{'.',47,0},{'`',50,0},{' ',49,0},
        {'!',18,1},{'@',19,1},{'#',20,1},{'$',21,1},{'^',22,1},{'%',23,1},{'+',24,1},{'(',25,1},{'&',26,1},
        {'_',27,1},{'*',28,1},{')',29,1},{'}',30,1},{'{',33,1},{'"',39,1},{':',41,1},{'|',42,1},{'<',43,1},
        {'?',44,1},{'>',47,1},{'~',50,1},
    };
    for (size_t i = 0; i < sizeof(table)/sizeof(table[0]); ++i) {
        if (table[i].ch == lc) {
            *outCode = table[i].code;
            *outShift = table[i].sh;
            return YES;
        }
    }
    return NO;
}

- (void)typeChar:(unichar)c {
    unichar lc = c;
    if (c >= 'A' && c <= 'Z') lc = (unichar)(c - 'A' + 'a');
    CGKeyCode code = 0; BOOL baseSh = NO;
    if (![self charToBaseCode:lc code:&code shift:&baseSh]) return;
    BOOL isLetter = (lc >= 'a' && lc <= 'z');
    BOOL wantShift = isLetter ? (self.shiftLatch ^ self.capsOn) : (baseSh ^ self.shiftLatch);
    CGEventFlags flags = self.currentFlags;
    if (wantShift) flags |= kCGEventFlagMaskShift;
    else flags &= ~((CGEventFlags)kCGEventFlagMaskShift);
    [self postKey:code flags:flags];
    [self clearLatchesAndRebuild];
}

- (void)pressSpecial:(CGKeyCode)code {
    CGEventFlags flags = self.currentFlags;
    [self postKey:code flags:flags];
    [self clearLatchesAndRebuild];
}

- (void)sendComboKey:(CGKeyCode)code flags:(CGEventFlags)flags {
    [self postKey:code flags:flags];
    [self clearLatchesAndRebuild];
}

- (void)clearLatchesAndRebuild {
    self.shiftLatch = NO;
    self.ctrlLatch = NO;
    self.optLatch = NO;
    self.cmdLatch = NO;
    [self rebuildKeys];
}

- (BOOL)isPinyinActive {
    TISInputSourceRef cur = TISCopyCurrentKeyboardInputSource();
    BOOL py = NO;
    if (cur) {
        CFStringRef sid = (CFStringRef)TISGetInputSourceProperty(cur, kTISPropertyInputSourceID);
        if (sid) {
            NSString *s = (__bridge NSString *)sid;
            if ([s containsString:@"SCIM"] || [s containsString:@"TCIM"] || [s containsString:@"Pinyin"]) py = YES;
        }
        CFRelease(cur);
    }
    return py;
}

- (void)selectInputSourceWithID:(NSString *)wantID fallbackLang:(NSString *)lang {
    CFArrayRef list = TISCreateInputSourceList(NULL, true);
    if (list) {
        CFIndex n = CFArrayGetCount(list);
        for (CFIndex i = 0; i < n; ++i) {
            TISInputSourceRef s = (TISInputSourceRef)CFArrayGetValueAtIndex(list, i);
            CFStringRef sid = (CFStringRef)TISGetInputSourceProperty(s, kTISPropertyInputSourceID);
            if (sid && [(__bridge NSString *)sid isEqualToString:wantID]) {
                TISSelectInputSource(s);
                CFRelease(list);
                return;
            }
        }
        CFRelease(list);
    }
    if ([wantID isEqualToString:@"com.apple.inputmethod.SCIM.ITABC"]) {
        list = TISCreateInputSourceList(NULL, true);
        if (list) {
            CFIndex n = CFArrayGetCount(list);
            for (CFIndex i = 0; i < n; ++i) {
                TISInputSourceRef s = (TISInputSourceRef)CFArrayGetValueAtIndex(list, i);
                CFStringRef bid = (CFStringRef)TISGetInputSourceProperty(s, kTISPropertyBundleID);
                if (bid && [(__bridge NSString *)bid containsString:@"SCIM"]) {
                    TISSelectInputSource(s);
                    CFRelease(list);
                    return;
                }
            }
            CFRelease(list);
        }
    }
    TISInputSourceRef lsrc = TISCopyInputSourceForLanguage((__bridge CFStringRef)lang);
    if (lsrc) { TISSelectInputSource(lsrc); CFRelease(lsrc); }
}

- (void)toggleLanguage {
    if ([self isPinyinActive]) [self selectInputSourceWithID:@"com.apple.keylayout.ABC" fallbackLang:@"en"];
    else [self selectInputSourceWithID:@"com.apple.inputmethod.SCIM.ITABC" fallbackLang:@"zh-Hans"];
    [self refreshLangLabel];
}

- (void)refreshLangLabel {
    BOOL py = [self isPinyinActive];
    if (self.langKeyView) self.langKeyView.title = py ? @"中" : @"ABC";
    if (self.topLangView) {
        self.topLangView.title = py ? @"拼音 · 中" : @"英文 · ABC";
        self.topLangView.toggleOn = py;
    }
}

// Unified calm color palette on liquid glass
- (NSColor *)normalKeyColor { return [NSColor colorWithWhite:1.0 alpha:0.23]; }
- (NSColor *)modKeyColor    { return [NSColor colorWithWhite:1.0 alpha:0.13]; }
- (NSColor *)pillColor      { return [NSColor colorWithWhite:1.0 alpha:0.15]; }

- (KbKeyView *)makeKey:(NSString *)title fontSize:(CGFloat)fs baseColor:(NSColor *)c toggle:(BOOL)tg action:(void (^)(void))act {
    KbKeyView *v = [[KbKeyView alloc] initWithFrame:NSMakeRect(0, 0, 10, 10)];
    v.title = title;
    v.fontSize = fs;
    v.baseColor = c ?: [self normalKeyColor];
    v.toggleOn = tg;
    v.onTap = act;
    return v;
}

// Lay out a row of KbKeyView with u-weights cleanly across the panel
- (void)layoutRowAtY:(CGFloat)y items:(NSArray *)kvList weights:(NSArray *)weights rowH:(CGFloat)rowH gap:(CGFloat)gap {
    CGFloat innerW = kKbW - kMargin * 2.0;
    CGFloat totalU = 0;
    for (NSNumber *w in weights) totalU += [w doubleValue];
    CGFloat avail = innerW - gap * (CGFloat)(kvList.count - 1);
    CGFloat unit = avail / totalU;
    CGFloat x = kMargin;
    for (NSUInteger i = 0; i < kvList.count; ++i) {
        KbKeyView *kv = kvList[i];
        CGFloat w = [weights[i] doubleValue] * unit;
        kv.frame = NSMakeRect(x, y, w, rowH);
        [self.keysContainer addSubview:kv];
        x += w + gap;
    }
}

- (NSString *)labelForChar:(NSString *)raw {
    if (self.page != 0 || raw.length != 1) return raw;
    unichar c = [raw characterAtIndex:0];
    BOOL sh = self.shiftLatch, caps = self.capsOn;
    if (c >= 'a' && c <= 'z') {
        return (sh ^ caps) ? [raw uppercaseString] : [raw lowercaseString];
    }
    if (!sh) return raw;
    switch (c) {
        case '1': return @"!"; case '2': return @"@"; case '3': return @"#"; case '4': return @"$";
        case '5': return @"%"; case '6': return @"^"; case '7': return @"&"; case '8': return @"*";
        case '9': return @"("; case '0': return @")"; case '-': return @"_"; case '=': return @"+";
        case '`': return @"~"; case '[': return @"{"; case ']': return @"}";
        case ';': return @":"; case '\'': return @"\""; case ',': return @"<"; case '.': return @">";
        case '/': return @"?";
    }
    return raw;
}

- (KbKeyView *)charKey:(NSString *)raw {
    NSString *lbl = [self labelForChar:raw];
    unichar ch = [raw characterAtIndex:0];
    return [self makeKey:lbl fontSize:18.0 baseColor:[self normalKeyColor] toggle:NO action:^{ [self typeChar:ch]; }];
}

- (void)rebuildKeys {
    if (!self.keysContainer) return;
    for (NSView *v in [self.keysContainer.subviews copy]) [v removeFromSuperview];

    CGFloat innerW = kKbW - kMargin * 2.0;
    (void)innerW;
    CGFloat rowH = 49.0, gap = 8.0;
    // 5 rows inside keysContainer (height = kKbH - 50 = 302, origin y = 8):
    // top row y = 244, then 187, 130, 73, 16
    CGFloat baseY = 16.0;
    CGFloat y0 = baseY + 4.0 * (rowH + gap);

    NSArray *r0, *r1, *r2, *r3;
    if (self.page == 0) {
        r0 = @[@"`",@"1",@"2",@"3",@"4",@"5",@"6",@"7",@"8",@"9",@"0",@"-",@"="];
        r1 = @[@"q",@"w",@"e",@"r",@"t",@"y",@"u",@"i",@"o",@"p",@"[",@"]",@"\\"];
        r2 = @[@"a",@"s",@"d",@"f",@"g",@"h",@"j",@"k",@"l",@";",@"'"];
        r3 = @[@"z",@"x",@"c",@"v",@"b",@"n",@"m",@",",@".",@"/"];
    } else if (self.page == 1) {
        r0 = @[@"1",@"2",@"3",@"4",@"5",@"6",@"7",@"8",@"9",@"0",@"-",@"="];
        r1 = @[@"@",@"#",@"$",@"%",@"^",@"&",@"*",@"(",@")"];
        r2 = @[@"!",@"~",@"`",@"'",@"\"",@";",@":",@"\\",@"|"];
        r3 = @[@"[",@"]",@"{",@"}",@"<",@">",@"?",@"/"];
    } else {
        r0 = @[@"1",@"2",@"3",@"4",@"5",@"6",@"7",@"8",@"9",@"0",@"(",@")"];
        r1 = @[@"!",@"@",@"#",@"$",@"%",@"^",@"&",@"*",@"-",@"_"];
        r2 = @[@"+",@"=",@"~",@"\\",@"|",@"{",@"}",@"[",@"]"];
        r3 = @[@"<",@">",@"?",@":",@";",@"'",@"\""];
    }

    // Row 0: 13 chars + backspace(1.7u)
    NSMutableArray *row0 = [NSMutableArray array];
    NSMutableArray *w0 = [NSMutableArray array];
    for (NSString *s in r0) { [row0 addObject:[self charKey:s]]; [w0 addObject:@1.0]; }
    [row0 addObject:[self makeKey:@"⌫" fontSize:19.0 baseColor:[self modKeyColor] toggle:NO action:^{ [self pressSpecial:51]; }]];
    [w0 addObject:@1.7];
    [self layoutRowAtY:y0 items:row0 weights:w0 rowH:rowH gap:gap];

    // Row 1: Tab(1.5u) + chars + right filler
    NSMutableArray *row1 = [NSMutableArray array];
    NSMutableArray *w1 = [NSMutableArray array];
    [row1 addObject:[self makeKey:@"tab" fontSize:13.5 baseColor:[self modKeyColor] toggle:NO action:^{ [self pressSpecial:48]; }]];
    [w1 addObject:@1.5];
    for (NSString *s in r1) { [row1 addObject:[self charKey:s]]; [w1 addObject:@1.0]; }
    // Fill width to 14.7u with a compact clear-modifiers key (or extra spacing via flexible weight)
    KbKeyView *clearMod = [self makeKey:@"清锁" fontSize:12.0 baseColor:[self modKeyColor] toggle:NO action:^{
        self.shiftLatch = NO; self.ctrlLatch = NO; self.optLatch = NO; self.cmdLatch = NO; [self rebuildKeys];
    }];
    [row1 addObject:clearMod];
    [w1 addObject:@1.2];
    [self layoutRowAtY:y0 - (rowH + gap) items:row1 weights:w1 rowH:rowH gap:gap];

    // Row 2: caps(1.8u) + chars + return(2.0u)
    NSMutableArray *row2 = [NSMutableArray array];
    NSMutableArray *w2 = [NSMutableArray array];
    [row2 addObject:[self makeKey:@"caps lock" fontSize:12.0 baseColor:[self modKeyColor] toggle:self.capsOn action:^{ self.capsOn = !self.capsOn; [self rebuildKeys]; }]];
    [w2 addObject:@1.8];
    for (NSString *s in r2) { [row2 addObject:[self charKey:s]]; [w2 addObject:@1.0]; }
    [row2 addObject:[self makeKey:@"return ↵" fontSize:13.5 baseColor:[self modKeyColor] toggle:NO action:^{ [self pressSpecial:36]; }]];
    [w2 addObject:@2.0];
    [self layoutRowAtY:y0 - 2.0 * (rowH + gap) items:row2 weights:w2 rowH:rowH gap:gap];

    // Row 3: shift(2.2u) + chars + right shift(1.4u) + up arrow(1.0u)
    NSMutableArray *row3 = [NSMutableArray array];
    NSMutableArray *w3 = [NSMutableArray array];
    [row3 addObject:[self makeKey:@"⇧" fontSize:18.0 baseColor:[self modKeyColor] toggle:self.shiftLatch action:^{ self.shiftLatch = !self.shiftLatch; [self rebuildKeys]; }]];
    [w3 addObject:@2.2];
    for (NSString *s in r3) { [row3 addObject:[self charKey:s]]; [w3 addObject:@1.0]; }
    [row3 addObject:[self makeKey:@"⇧" fontSize:18.0 baseColor:[self modKeyColor] toggle:self.shiftLatch action:^{ self.shiftLatch = !self.shiftLatch; [self rebuildKeys]; }]];
    [w3 addObject:@1.4];
    [row3 addObject:[self makeKey:@"↑" fontSize:17.0 baseColor:[self modKeyColor] toggle:NO action:^{ [self pressSpecial:126]; }]];
    [w3 addObject:@1.0];
    [self layoutRowAtY:y0 - 3.0 * (rowH + gap) items:row3 weights:w3 rowH:rowH gap:gap];

    // Row 4 (bottom): 123 | ctrl | opt | cmd | space | cmd | 中 | ← | ↓ | →
    NSString *pgTitle = (self.page == 0) ? @"123" : (self.page == 1 ? @"#+=" : @"ABC");
    KbKeyView *kPg = [self makeKey:pgTitle fontSize:14.0 baseColor:[self modKeyColor] toggle:NO action:^{ self.page = (self.page + 1) % 3; [self rebuildKeys]; }];
    KbKeyView *kCtrl = [self makeKey:@"control" fontSize:12.0 baseColor:[self modKeyColor] toggle:self.ctrlLatch action:^{ self.ctrlLatch = !self.ctrlLatch; [self rebuildKeys]; }];
    KbKeyView *kOpt = [self makeKey:@"option" fontSize:12.0 baseColor:[self modKeyColor] toggle:self.optLatch action:^{ self.optLatch = !self.optLatch; [self rebuildKeys]; }];
    KbKeyView *kCmd1 = [self makeKey:@"command" fontSize:12.0 baseColor:[self modKeyColor] toggle:self.cmdLatch action:^{ self.cmdLatch = !self.cmdLatch; [self rebuildKeys]; }];
    KbKeyView *kSpace = [self makeKey:@"空格" fontSize:14.0 baseColor:[self normalKeyColor] toggle:NO action:^{ [self typeChar:' ']; }];
    KbKeyView *kLang = [self makeKey:@"中/英" fontSize:13.5 baseColor:[self pillColor] toggle:NO action:^{ [self toggleLanguage]; }];
    KbKeyView *kLeft = [self makeKey:@"←" fontSize:17.0 baseColor:[self modKeyColor] toggle:NO action:^{ [self pressSpecial:123]; }];
    KbKeyView *kDown = [self makeKey:@"↓" fontSize:17.0 baseColor:[self modKeyColor] toggle:NO action:^{ [self pressSpecial:125]; }];
    KbKeyView *kRight = [self makeKey:@"→" fontSize:17.0 baseColor:[self modKeyColor] toggle:NO action:^{ [self pressSpecial:124]; }];

    self.langKeyView = kLang;
    NSArray *row4 = @[kPg, kCtrl, kOpt, kCmd1, kSpace, kLang, kLeft, kDown, kRight];
    NSArray *w4   = @[@1.2, @1.1, @1.1, @1.3, @4.9, @1.2, @1.0, @1.0, @1.0]; // total 14.9
    [self layoutRowAtY:y0 - 4.0 * (rowH + gap) items:row4 weights:w4 rowH:rowH gap:gap];
}

- (void)buildPanel {
    if (self.panel) return;
    NSRect frame = NSMakeRect(0, 0, kKbW, kKbH);
    KbPanel *p = [[KbPanel alloc] initWithContentRect:frame
                                           styleMask:(NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel)
                                             backing:NSBackingStoreBuffered
                                               defer:NO];
    p.level = NSStatusWindowLevel;
    p.opaque = NO;
    p.backgroundColor = [NSColor clearColor];
    p.hasShadow = NO;
    p.releasedWhenClosed = NO;
    p.hidesOnDeactivate = NO;
    p.movableByWindowBackground = NO;
    p.becomesKeyOnlyIfNeeded = NO;
    p.collectionBehavior = (NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary);

    // Liquid Glass background (real vibrancy once reduceTransparency is disabled)
    NSVisualEffectView *ve = [[NSVisualEffectView alloc] initWithFrame:frame];
    ve.material = NSVisualEffectMaterialHUDWindow;
    ve.blendingMode = NSVisualEffectBlendingModeBehindWindow;
    ve.state = NSVisualEffectStateActive;
    ve.appearance = [NSAppearance appearanceNamed:NSAppearanceNameDarkAqua];
    ve.wantsLayer = YES;
    ve.layer.cornerRadius = 20.0;
    ve.layer.masksToBounds = YES;
    ve.layer.borderWidth = 1.0;
    ve.layer.borderColor = [[NSColor whiteColor] colorWithAlphaComponent:0.16].CGColor;
    p.contentView = ve;

    // Draggable header band (height 42)
    CGFloat hdrH = 42.0, hdrY = kKbH - hdrH;
    KbHeaderView *hdr = [[KbHeaderView alloc] initWithFrame:NSMakeRect(0, hdrY, kKbW, hdrH)];
    [ve addSubview:hdr];

    // Small pill helper for header
    CGFloat xL = kMargin;
    CGFloat btnH = 27.0, btnY = hdrY + (hdrH - btnH) * 0.5;

    KbKeyView *topLang = [self makeKey:@"英文 · ABC" fontSize:12.5 baseColor:[self pillColor] toggle:NO action:^{ [self toggleLanguage]; }];
    topLang.frame = NSMakeRect(xL, btnY, 108, btnH);
    [ve addSubview:topLang];
    self.topLangView = topLang;
    xL += 116;

    NSArray *leftPills = @[
        @[@"esc", @50.0, @1],
        @[@"⌘空格", @60.0, @2],
        @[@"⌘C", @50.0, @3],
        @[@"⌘V", @50.0, @4],
        @[@"⌘A", @50.0, @5],
    ];
    for (NSArray *it in leftPills) {
        NSString *t = it[0];
        CGFloat w = [it[1] doubleValue];
        NSInteger k = [it[2] integerValue];
        KbKeyView *kv = [self makeKey:t fontSize:12.0 baseColor:[self pillColor] toggle:NO action:^{
            switch (k) {
                case 1: [self pressSpecial:53]; break;
                case 2: [self sendComboKey:49 flags:kCGEventFlagMaskCommand]; break;
                case 3: [self sendComboKey:8 flags:kCGEventFlagMaskCommand]; break;
                case 4: [self sendComboKey:9 flags:kCGEventFlagMaskCommand]; break;
                case 5: [self sendComboKey:0 flags:kCGEventFlagMaskCommand]; break;
            }
        }];
        kv.frame = NSMakeRect(xL, btnY, w, btnH);
        [ve addSubview:kv];
        xL += w + 8.0;
    }

    NSTextField *hint = [NSTextField labelWithString:@"按住这里拖动键盘"];
    hint.font = [NSFont systemFontOfSize:11.5 weight:NSFontWeightRegular];
    hint.textColor = [NSColor colorWithWhite:1.0 alpha:0.45];
    hint.sizeToFit;
    hint.frame = NSMakeRect(NSMidX(frame) - hint.frame.size.width * 0.5, btnY + 5.0, hint.frame.size.width, 18);
    [hdr addSubview:hint];

    // Right pills
    KbKeyView *hideBtn = [self makeKey:@"收起 ⌄" fontSize:12.5 baseColor:[self pillColor] toggle:NO action:^{
        self.manualHideUntil = [[NSDate date] timeIntervalSince1970] + 18.0;
        [self.panel orderOut:nil];
    }];
    CGFloat xr = kKbW - kMargin - 74.0;
    hideBtn.frame = NSMakeRect(xr, btnY, 74, btnH);
    [ve addSubview:hideBtn];

    KbKeyView *quitBtn = [self makeKey:@"⌘Q" fontSize:12.0 baseColor:[self pillColor] toggle:NO action:^{ [self sendComboKey:12 flags:kCGEventFlagMaskCommand]; }];
    quitBtn.frame = NSMakeRect(xr - 56.0, btnY, 50, btnH);
    [ve addSubview:quitBtn];

    KbKeyView *closeWinBtn = [self makeKey:@"⌘W" fontSize:12.0 baseColor:[self pillColor] toggle:NO action:^{ [self sendComboKey:13 flags:kCGEventFlagMaskCommand]; }];
    closeWinBtn.frame = NSMakeRect(xr - 112.0, btnY, 50, btnH);
    [ve addSubview:closeWinBtn];

    self.keysContainer = [[NSView alloc] initWithFrame:NSMakeRect(0, 8, kKbW, kKbH - hdrH - 10)];
    [ve addSubview:self.keysContainer];

    self.panel = p;
    [self rebuildKeys];
    [self refreshLangLabel];
}

- (void)positionBottomCenter {
    if (self.userMoved) return;
    NSScreen *scr = [NSScreen mainScreen];
    NSRect sf = scr ? scr.frame : NSMakeRect(0, 0, 1696, 1200);
    NSRect vf = scr ? scr.visibleFrame : sf;
    // Adapt width to actual logical screen width so it always spans cleanly (90% width, centered)
    CGFloat w = MIN(kKbW, NSWidth(sf) * 0.90);
    if (w < 1100) w = NSWidth(sf) * 0.96;
    NSRect r = self.panel.frame;
    r.size.width = w;
    r.size.height = kKbH;
    [self.panel setFrame:r display:NO];
    CGFloat x = NSMinX(sf) + (NSWidth(sf) - w) * 0.5;
    // Sit right above Dock so it does not cover Dock icons (visibleFrame bottom already excludes Dock)
    CGFloat y = NSMinY(vf) + 6.0;
    if (y < NSMinY(sf) + 60.0) y = NSMinY(sf) + 60.0;
    [self.panel setFrameOrigin:NSMakePoint(x, y)];
}

- (void)togglePanel {
    if (!self.panel) [self buildPanel];
    if (self.panel.isVisible) {
        [self.panel orderOut:nil];
    } else {
        self.manualHideUntil = 0;
        self.userMoved = NO;
        [self positionBottomCenter];
        [self.panel orderFrontRegardless];
        [self refreshLangLabel];
    }
}

- (void)checkFocusedField {
    if (!self.panel || self.panel.isVisible) return;
    if ([[NSDate date] timeIntervalSince1970] < self.manualHideUntil) return;
    if (!AXIsProcessTrusted()) return;
    AXUIElementRef sys = AXUIElementCreateSystemWide();
    if (!sys) return;
    AXUIElementSetMessagingTimeout(sys, 0.25);
    CFTypeRef focusedRef = NULL;
    AXError err = AXUIElementCopyAttributeValue(sys, kAXFocusedUIElementAttribute, &focusedRef);
    CFRelease(sys);
    if (err != kAXErrorSuccess || !focusedRef) {
        if (focusedRef) CFRelease(focusedRef);
        return;
    }
    AXUIElementRef focused = (AXUIElementRef)focusedRef;
    CFTypeRef roleRef = NULL, subRef = NULL;
    BOOL isText = NO;
    if (AXUIElementCopyAttributeValue(focused, kAXRoleAttribute, &roleRef) == kAXErrorSuccess && roleRef) {
        NSString *r = (__bridge NSString *)roleRef;
        if ([r isEqualToString:@"AXTextField"] || [r isEqualToString:@"AXTextArea"] ||
            [r isEqualToString:@"AXSearchField"] || [r isEqualToString:@"AXComboBox"]) isText = YES;
        CFRelease(roleRef);
    }
    if (!isText && AXUIElementCopyAttributeValue(focused, kAXSubroleAttribute, &subRef) == kAXErrorSuccess && subRef) {
        NSString *sr = (__bridge NSString *)subRef;
        if ([sr isEqualToString:@"AXSecureTextField"]) isText = YES;
        CFRelease(subRef);
    }
    CFRelease(focused);
    if (isText) {
        self.userMoved = NO;
        [self positionBottomCenter];
        [self.panel orderFrontRegardless];
        [self refreshLangLabel];
    }
}

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    (void)notification;
    self.eventSource = CGEventSourceCreate(kCGEventSourceStateCombinedSessionState);
    if (!self.eventSource) self.eventSource = CGEventSourceCreate(kCGEventSourceStateHIDSystemState);

    NSDictionary *opts = @{ (__bridge NSString *)kAXTrustedCheckOptionPrompt : @NO };
    (void)AXIsProcessTrustedWithOptions((__bridge CFDictionaryRef)opts);

    self.statusItem = [[NSStatusBar systemStatusBar] statusItemWithLength:NSVariableStatusItemLength];
    self.statusItem.button.title = @"⌨";
    self.statusItem.button.font = [NSFont systemFontOfSize:16.0 weight:NSFontWeightMedium];
    self.statusItem.button.toolTip = @"虚拟键盘（点击展开/收起）";
    self.statusItem.button.target = self;
    self.statusItem.button.action = @selector(togglePanel);

    [self buildPanel];
    [self positionBottomCenter];
    [self.panel orderOut:nil];
    printf("KB_LAUNCHED ax_trusted_init=%d\n", AXIsProcessTrusted() ? 1 : 0); fflush(stdout);
    [NSTimer scheduledTimerWithTimeInterval:5.0 repeats:NO block:^(NSTimer *t) {
        (void)t;
        printf("KB_AX_TRUSTED_5S=%d\n", AXIsProcessTrusted() ? 1 : 0); fflush(stdout);
    }];
    self.focusTimer = [NSTimer scheduledTimerWithTimeInterval:0.6 target:self selector:@selector(checkFocusedField) userInfo:nil repeats:YES];
    if ([[[NSProcessInfo processInfo] arguments] containsObject:@"--show"]) {
        [self positionBottomCenter];
        [self.panel orderFrontRegardless];
        [self refreshLangLabel];
    }
}
@end

int main(int argc, const char *argv[]) {
    (void)argc; (void)argv;
    @autoreleasepool {
        NSApplication *app = [NSApplication sharedApplication];
        [app setActivationPolicy:NSApplicationActivationPolicyAccessory];
        KbController *ctrl = [[KbController alloc] init];
        app.delegate = ctrl;
        [app run];
    }
    return 0;
}
