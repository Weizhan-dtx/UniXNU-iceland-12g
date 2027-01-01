// PadKeyboard: touch-first on-screen virtual keyboard for OPD2513 macOS 27.
// - Non-activating NSPanel (canBecomeKeyWindow=NO): never steals keyboard focus from target field.
// - Real ANSI virtual keycodes + modifier flags via CGEventPost (works in password fields & Pinyin IME).
// - One-shot sticky Shift/Ctrl/Opt/Cmd latches (highlighted, auto-clear after next key).
// - 中/EN button switches macOS input source (Pinyin ITABC <-> ABC) via Carbon TIS API.
// - Shortcut row (paste/copy/cut/select-all/undo/close/quit/input switch) for touch-only workflows.
// - Solid color layers + hasShadow=NO + custom views only (no blur fog, no focus rings, no shadow halos).
#import <Cocoa/Cocoa.h>
#import <Carbon/Carbon.h>
#import <ApplicationServices/ApplicationServices.h>

static const CGFloat kKbW = 1120.0;
static const CGFloat kKbH = 352.0;
static const CGFloat kMargin = 12.0;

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
@end

@implementation KbKeyView
- (instancetype)initWithFrame:(NSRect)frame {
    self = [super initWithFrame:frame];
    if (self) {
        self.wantsLayer = YES;
        _baseColor = [NSColor colorWithSRGBRed:0.23 green:0.24 blue:0.29 alpha:1.0];
        _textColor = [NSColor whiteColor];
        _title = @"";
        self.layer.cornerRadius = 8.0;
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
    NSColor *bg = self.baseColor ?: [NSColor darkGrayColor];
    if (self.toggleOn) bg = [NSColor colorWithSRGBRed:0.05 green:0.45 blue:0.95 alpha:1.0];
    if (self.pressed) bg = [NSColor colorWithSRGBRed:0.14 green:0.56 blue:1.0 alpha:1.0];
    [bg setFill];
    NSBezierPath *bp = [NSBezierPath bezierPathWithRoundedRect:NSInsetRect(self.bounds, 0.5, 0.5) xRadius:8 yRadius:8];
    [bp fill];
    [[[NSColor whiteColor] colorWithAlphaComponent:0.13] setStroke];
    bp.lineWidth = 1.0;
    [bp stroke];

    NSDictionary *attr = @{
        NSFontAttributeName: [NSFont systemFontOfSize:(self.title.length > 4 ? 12.5 : 16.0) weight:NSFontWeightMedium],
        NSForegroundColorAttributeName: self.textColor ?: [NSColor whiteColor]
    };
    NSSize sz = [self.title sizeWithAttributes:attr];
    [self.title drawAtPoint:NSMakePoint(NSMidX(self.bounds) - sz.width * 0.5, NSMidY(self.bounds) - sz.height * 0.5) withAttributes:attr];
}
- (void)mouseDown:(NSEvent *)e {
    (void)e;
    self.pressed = YES;
    if (self.onTap) self.onTap();
}
- (void)mouseUp:(NSEvent *)e { (void)e; self.pressed = NO; }
@end

@interface KbController : NSObject <NSApplicationDelegate>
@property (strong) KbPanel *panel;
@property (strong) NSStatusItem *statusItem;
@property (strong) NSView *keysContainer;
@property (strong) KbKeyView *langKeyView;
@property (strong) KbKeyView *shiftBtn1;
@property (strong) KbKeyView *shiftBtn2;
@property (strong) NSTimer *focusTimer;
@property (assign) CGEventSourceRef eventSource;
@property (assign) BOOL shiftLatch;
@property (assign) BOOL capsOn;
@property (assign) BOOL ctrlLatch;
@property (assign) BOOL optLatch;
@property (assign) BOOL cmdLatch;
@property (assign) NSInteger page; // 0 = ABC, 1 = 123, 2 = #+=
@property (assign) NSTimeInterval manualHideUntil;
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

// Pass base character (lowercase letter or unshifted symbol on ABC page, or literal symbol on symbol pages).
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
    if (!self.langKeyView) return;
    BOOL py = [self isPinyinActive];
    self.langKeyView.title = py ? @"输入法：拼音（点击切英文）" : @"输入法：ABC（点击切拼音）";
}

- (KbKeyView *)makeBtnIn:(NSView *)parent rect:(NSRect)r title:(NSString *)title color:(NSColor *)col action:(void (^)(void))act {
    KbKeyView *v = [[KbKeyView alloc] initWithFrame:r];
    v.title = title;
    if (col) v.baseColor = col;
    v.onTap = act;
    [parent addSubview:v];
    return v;
}

- (NSString *)displayForBase:(NSString *)baseShiftStr raw:(NSString *)rawStr shift:(BOOL)sh caps:(BOOL)caps page0:(BOOL)isP0 {
    if (!isP0) return rawStr;
    if (rawStr.length != 1) return rawStr;
    unichar c = [rawStr characterAtIndex:0];
    if (c >= 'a' && c <= 'z') return (sh ^ caps) ? [rawStr uppercaseString] : [rawStr lowercaseString];
    if (!sh) return rawStr;
    switch (c) {
        case '1': return @"!"; case '2': return @"@"; case '3': return @"#"; case '4': return @"$";
        case '5': return @"%"; case '6': return @"^"; case '7': return @"&"; case '8': return @"*";
        case '9': return @"("; case '0': return @")"; case '-': return @"_"; case '=': return @"+";
        case '`': return @"~"; case '[': return @"{"; case ']': return @"}";
        case ';': return @":"; case '\'': return @"\""; case ',': return @"<"; case '.': return @">";
        case '/': return @"?";
    }
    (void)baseShiftStr;
    return rawStr;
}

- (void)rebuildKeys {
    if (!self.keysContainer) return;
    for (NSView *v in [self.keysContainer.subviews copy]) [v removeFromSuperview];

    NSColor *modColor = [NSColor colorWithSRGBRed:0.19 green:0.21 blue:0.26 alpha:1.0];
    NSColor *accentMod = [NSColor colorWithSRGBRed:0.10 green:0.35 blue:0.65 alpha:1.0];

    CGFloat innerW = kKbW - kMargin * 2.0;
    CGFloat rowH = 45.0, gap = 7.0;
    CGFloat baseY = 41.0;
    CGFloat yTop = baseY + 4.0 * (rowH + gap);
    BOOL isP0 = (self.page == 0);

    NSArray *r0, *r1, *r2, *r3;
    if (isP0) {
        r0 = @[@"`",@"1",@"2",@"3",@"4",@"5",@"6",@"7",@"8",@"9",@"0",@"-",@"="];
        r1 = @[@"q",@"w",@"e",@"r",@"t",@"y",@"u",@"i",@"o",@"p",@"[",@"]"];
        r2 = @[@"a",@"s",@"d",@"f",@"g",@"h",@"j",@"k",@"l",@";",@"'"];
        r3 = @[@"z",@"x",@"c",@"v",@"b",@"n",@"m",@",",@".",@"/"];
    } else if (self.page == 1) {
        r0 = @[@"1",@"2",@"3",@"4",@"5",@"6",@"7",@"8",@"9",@"0",@"-",@"="];
        r1 = @[@"@",@"#",@"$",@"%",@"^",@"&",@"*",@"(",@")",@"-",@"_"];
        r2 = @[@"!",@"~",@"`",@"'",@"\"",@";",@":",@"\\",@"|",@"?"];
        r3 = @[@"[",@"]",@"{",@"}",@"<",@">",@"/",@".",@",",@"+"];
    } else {
        r0 = @[@"1",@"2",@"3",@"4",@"5",@"6",@"7",@"8",@"9",@"0",@"(",@")"];
        r1 = @[@"!",@"@",@"#",@"$",@"%",@"^",@"&",@"*",@"-",@"_"];
        r2 = @[@"+",@"=",@"~",@"`",@"\\",@"|",@"{",@"}",@"[",@"]"];
        r3 = @[@"<",@">",@"?",@":",@";",@"'",@"\"",@",",@".",@"/"];
    }

    // Row 0
    {
        CGFloat y = yTop;
        CGFloat backspaceW = 88.0;
        CGFloat avail = innerW - backspaceW - gap;
        CGFloat kw = (avail - gap * (r0.count - 1)) / r0.count;
        CGFloat x = kMargin;
        for (NSString *s in r0) {
            NSString *lbl = [self displayForBase:@"" raw:s shift:self.shiftLatch caps:self.capsOn page0:isP0];
            NSString *tap = s;
            [self makeBtnIn:self.keysContainer rect:NSMakeRect(x, y, kw, rowH) title:lbl color:nil action:^{ [self typeChar:[tap characterAtIndex:0]]; }];
            x += kw + gap;
        }
        [self makeBtnIn:self.keysContainer rect:NSMakeRect(x, y, backspaceW, rowH) title:@"⌫ 删除" color:modColor action:^{ [self pressSpecial:51]; }];
    }

    // Row 1 (+ Tab)
    {
        CGFloat y = yTop - (rowH + gap);
        CGFloat tabW = 92.0;
        CGFloat avail = innerW - tabW - gap;
        CGFloat kw = (avail - gap * (r1.count - 1)) / r1.count;
        CGFloat x = kMargin;
        [self makeBtnIn:self.keysContainer rect:NSMakeRect(x, y, tabW, rowH) title:@"Tab" color:modColor action:^{ [self pressSpecial:48]; }];
        x += tabW + gap;
        for (NSString *s in r1) {
            NSString *lbl = [self displayForBase:@"" raw:s shift:self.shiftLatch caps:self.capsOn page0:isP0];
            NSString *tap = s;
            [self makeBtnIn:self.keysContainer rect:NSMakeRect(x, y, kw, rowH) title:lbl color:nil action:^{ [self typeChar:[tap characterAtIndex:0]]; }];
            x += kw + gap;
        }
    }

    // Row 2 (+ Caps + Return)
    {
        CGFloat y = yTop - 2.0 * (rowH + gap);
        CGFloat capsW = 100.0, retW = 108.0;
        CGFloat avail = innerW - capsW - retW - gap * 2.0;
        CGFloat kw = (avail - gap * (r2.count - 1)) / r2.count;
        CGFloat x = kMargin;
        KbKeyView *capBtn = [self makeBtnIn:self.keysContainer rect:NSMakeRect(x, y, capsW, rowH) title:(self.capsOn ? @"大写锁" : @"Caps") color:(self.capsOn ? accentMod : modColor) action:^{
            self.capsOn = !self.capsOn; [self rebuildKeys];
        }];
        capBtn.toggleOn = self.capsOn;
        x += capsW + gap;
        for (NSString *s in r2) {
            NSString *lbl = [self displayForBase:@"" raw:s shift:self.shiftLatch caps:self.capsOn page0:isP0];
            NSString *tap = s;
            [self makeBtnIn:self.keysContainer rect:NSMakeRect(x, y, kw, rowH) title:lbl color:nil action:^{ [self typeChar:[tap characterAtIndex:0]]; }];
            x += kw + gap;
        }
        [self makeBtnIn:self.keysContainer rect:NSMakeRect(x, y, retW, rowH) title:@"↩ 回车" color:accentMod action:^{ [self pressSpecial:36]; }];
    }

    // Row 3 (+ Shift + arrows)
    {
        CGFloat y = yTop - 3.0 * (rowH + gap);
        CGFloat shW = 94.0, arrowW = 44.0;
        CGFloat arrowsTotal = arrowW * 4.0 + gap * 3.0;
        CGFloat avail = innerW - shW - arrowsTotal - gap * 2.0;
        CGFloat kw = (avail - gap * (r3.count - 1)) / r3.count;
        CGFloat x = kMargin;
        KbKeyView *shBtn = [self makeBtnIn:self.keysContainer rect:NSMakeRect(x, y, shW, rowH) title:(self.shiftLatch ? @"⇧ 已锁" : @"⇧ Shift") color:(self.shiftLatch ? accentMod : modColor) action:^{
            self.shiftLatch = !self.shiftLatch; [self rebuildKeys];
        }];
        shBtn.toggleOn = self.shiftLatch;
        x += shW + gap;
        for (NSString *s in r3) {
            NSString *lbl = [self displayForBase:@"" raw:s shift:self.shiftLatch caps:self.capsOn page0:isP0];
            NSString *tap = s;
            [self makeBtnIn:self.keysContainer rect:NSMakeRect(x, y, kw, rowH) title:lbl color:nil action:^{ [self typeChar:[tap characterAtIndex:0]]; }];
            x += kw + gap;
        }
        x += gap;
        [self makeBtnIn:self.keysContainer rect:NSMakeRect(x, y, arrowW, rowH) title:@"↑" color:modColor action:^{ [self pressSpecial:126]; }]; x += arrowW + gap;
        [self makeBtnIn:self.keysContainer rect:NSMakeRect(x, y, arrowW, rowH) title:@"←" color:modColor action:^{ [self pressSpecial:123]; }]; x += arrowW + gap;
        [self makeBtnIn:self.keysContainer rect:NSMakeRect(x, y, arrowW, rowH) title:@"↓" color:modColor action:^{ [self pressSpecial:125]; }]; x += arrowW + gap;
        [self makeBtnIn:self.keysContainer rect:NSMakeRect(x, y, arrowW, rowH) title:@"→" color:modColor action:^{ [self pressSpecial:124]; }];
    }

    // Row 4 (bottom modifiers + page + space + esc/backspace)
    {
        CGFloat y = yTop - 4.0 * (rowH + gap);
        NSString *pgTitle = (self.page == 0) ? @"123" : (self.page == 1 ? @"#+=" : @"ABC");
        NSArray *defs = @[
            @{@"t": pgTitle, @"w": @82.0, @"a": @1},
            @{@"t": @"中/EN", @"w": @80.0, @"a": @2},
            @{@"t": (self.ctrlLatch ? @"⌃ 已锁" : @"⌃ Ctrl"), @"w": @76.0, @"a": @3},
            @{@"t": (self.optLatch ? @"⌥ 已锁" : @"⌥ Opt"), @"w": @76.0, @"a": @4},
            @{@"t": (self.cmdLatch ? @"⌘ 已锁" : @"⌘ Cmd"), @"w": @82.0, @"a": @5},
            @{@"t": @"空格 Space", @"w": @0.0, @"a": @6},
            @{@"t": @"Esc", @"w": @64.0, @"a": @7},
            @{@"t": @"⌫ 退格", @"w": @84.0, @"a": @8},
        ];
        CGFloat fixedW = 0;
        for (NSDictionary *d in defs) {
            CGFloat w = [d[@"w"] doubleValue];
            if (w > 0) fixedW += w;
        }
        CGFloat spaceW = innerW - fixedW - gap * (CGFloat)(defs.count - 1);
        CGFloat x = kMargin;
        for (NSDictionary *d in defs) {
            NSString *t = d[@"t"];
            CGFloat w = [d[@"w"] doubleValue];
            if (w == 0.0) w = spaceW;
            NSInteger a = [d[@"a"] integerValue];
            BOOL isLatch = (a == 3 && self.ctrlLatch) || (a == 4 && self.optLatch) || (a == 5 && self.cmdLatch);
            NSColor *col = isLatch ? accentMod : ((a == 1 || a == 2) ? accentMod : modColor);
            KbKeyView *kv = [self makeBtnIn:self.keysContainer rect:NSMakeRect(x, y, w, rowH) title:t color:col action:^{
                switch (a) {
                    case 1: self.page = (self.page + 1) % 3; [self rebuildKeys]; break;
                    case 2: [self toggleLanguage]; break;
                    case 3: self.ctrlLatch = !self.ctrlLatch; [self rebuildKeys]; break;
                    case 4: self.optLatch = !self.optLatch; [self rebuildKeys]; break;
                    case 5: self.cmdLatch = !self.cmdLatch; [self rebuildKeys]; break;
                    case 6: [self typeChar:' ']; break;
                    case 7: self.ctrlLatch = NO; self.optLatch = NO; self.cmdLatch = NO; self.shiftLatch = NO; [self pressSpecial:53]; break;
                    case 8: [self pressSpecial:51]; break;
                }
            }];
            kv.toggleOn = isLatch;
            x += w + gap;
        }
    }

    // Bottom shortcut bar (y = 0..34)
    {
        CGFloat y = 0.0, sh = 34.0;
        NSArray *bar = @[
            @[@"⌘V 粘贴", @9, @1],
            @[@"⌘C 复制", @8, @1],
            @[@"⌘X 剪切", @7, @1],
            @[@"⌘A 全选", @0, @1],
            @[@"⌘Z 撤销", @6, @1],
            @[@"⌘W 关窗", @13, @1],
            @[@"⌘Q 退出", @12, @1],
            @[@"中英切换", @0, @2],
            @[@"收起键盘", @0, @3],
        ];
        CGFloat bw = (innerW - gap * (CGFloat)(bar.count - 1)) / bar.count;
        CGFloat x = kMargin;
        for (NSArray *b in bar) {
            NSString *t = b[0];
            CGKeyCode kc = (CGKeyCode)[b[1] intValue];
            NSInteger kind = [b[2] integerValue];
            NSColor *col = (kind == 3) ? [NSColor colorWithSRGBRed:0.38 green:0.16 blue:0.18 alpha:1.0] : [NSColor colorWithSRGBRed:0.16 green:0.28 blue:0.36 alpha:1.0];
            [self makeBtnIn:self.keysContainer rect:NSMakeRect(x, y, bw, sh) title:t color:col action:^{
                if (kind == 1) [self sendComboKey:kc flags:kCGEventFlagMaskCommand];
                else if (kind == 2) [self toggleLanguage];
                else { self.manualHideUntil = [[NSDate date] timeIntervalSince1970] + 20.0; [self.panel orderOut:nil]; }
            }];
            x += bw + gap;
        }
    }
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

    NSView *root = [[NSView alloc] initWithFrame:frame];
    root.wantsLayer = YES;
    root.appearance = [NSAppearance appearanceNamed:NSAppearanceNameDarkAqua];
    root.layer.backgroundColor = [NSColor colorWithSRGBRed:0.11 green:0.12 blue:0.15 alpha:0.98].CGColor;
    root.layer.cornerRadius = 16.0;
    root.layer.masksToBounds = YES;
    root.layer.borderWidth = 1.0;
    root.layer.borderColor = [[NSColor whiteColor] colorWithAlphaComponent:0.18].CGColor;
    p.contentView = root;

    KbHeaderView *hdr = [[KbHeaderView alloc] initWithFrame:NSMakeRect(0, kKbH - 40, kKbW, 40)];
    hdr.wantsLayer = YES;
    hdr.layer.backgroundColor = [NSColor colorWithSRGBRed:0.16 green:0.17 blue:0.22 alpha:1.0].CGColor;
    [root addSubview:hdr];

    NSTextField *title = [NSTextField labelWithString:@"⌨ 触摸小键盘"];
    title.frame = NSMakeRect(kMargin, kKbH - 29, 128, 20);
    title.font = [NSFont systemFontOfSize:13 weight:NSFontWeightBold];
    title.textColor = [NSColor whiteColor];
    [root addSubview:title];

    self.langKeyView = [self makeBtnIn:root rect:NSMakeRect(150, kKbH - 35, 310, 30) title:@"输入法" color:[NSColor colorWithSRGBRed:0.14 green:0.28 blue:0.40 alpha:1.0] action:^{ [self toggleLanguage]; }];

    // Header hint label (pure text)
    NSTextField *hint = [NSTextField labelWithString:@"Shift/Ctrl/⌥/⌘ 点一下锁存下一键 · 顶部拖动"];
    hint.frame = NSMakeRect(476, kKbH - 29, 510, 20);
    hint.font = [NSFont systemFontOfSize:11.5 weight:NSFontWeightRegular];
    hint.textColor = [NSColor colorWithWhite:0.78 alpha:1.0];
    [root addSubview:hint];

    [self makeBtnIn:root rect:NSMakeRect(kKbW - 96, kKbH - 35, 82, 30) title:@"收起 ×" color:[NSColor colorWithSRGBRed:0.38 green:0.16 blue:0.18 alpha:1.0] action:^{
        self.manualHideUntil = [[NSDate date] timeIntervalSince1970] + 20.0;
        [self.panel orderOut:nil];
    }];

    self.keysContainer = [[NSView alloc] initWithFrame:NSMakeRect(0, 10, kKbW, kKbH - 50)];
    [root addSubview:self.keysContainer];

    self.panel = p;
    [self rebuildKeys];
    [self refreshLangLabel];
}

- (void)positionBottomCenter {
    NSScreen *scr = [NSScreen mainScreen];
    NSRect vf = scr ? scr.visibleFrame : NSMakeRect(0, 0, 1696, 1200);
    CGFloat x = NSMinX(vf) + (vf.size.width - kKbW) * 0.5;
    CGFloat y = NSMinY(vf) + 8.0;
    [self.panel setFrameOrigin:NSMakePoint(x, y)];
}

- (void)togglePanel {
    if (!self.panel) [self buildPanel];
    if (self.panel.isVisible) {
        [self.panel orderOut:nil];
    } else {
        self.manualHideUntil = 0;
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
    self.statusItem.button.title = @"⌨ 键盘";
    self.statusItem.button.font = [NSFont systemFontOfSize:13.0 weight:NSFontWeightMedium];
    self.statusItem.button.toolTip = @"点击展开/收起虚拟小键盘（点文字框也会自动弹出）";
    self.statusItem.button.target = self;
    self.statusItem.button.action = @selector(togglePanel);

    [self buildPanel];
    [self.panel orderOut:nil];
    printf("KB_LAUNCHED ax_trusted_init=%d\n", AXIsProcessTrusted() ? 1 : 0); fflush(stdout);
    [NSTimer scheduledTimerWithTimeInterval:5.0 repeats:NO block:^(NSTimer *t) {
        (void)t;
        printf("KB_AX_TRUSTED_5S=%d\n", AXIsProcessTrusted() ? 1 : 0); fflush(stdout);
    }];
    self.focusTimer = [NSTimer scheduledTimerWithTimeInterval:0.6 target:self selector:@selector(checkFocusedField) userInfo:nil repeats:YES];
    if ([[[NSProcessInfo processInfo] arguments] containsObject:@"--show"]) {
        [self.panel orderFrontRegardless];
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
