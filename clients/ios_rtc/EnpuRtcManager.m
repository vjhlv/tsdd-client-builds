//
//  EnpuRtcManager.m
//  恩普内部通信（方案B · 雾光淡蓝）iOS 原生 1v1 WebRTC 音视频通话实现
//

#import "EnpuRtcManager.h"
#import <AVFoundation/AVFoundation.h>
#import <AudioToolbox/AudioToolbox.h>
#import <CoreMedia/CoreMedia.h>
#import <WebKit/WebKit.h>
#import <Security/Security.h>
#import <WuKongBase/WuKongBase.h>
#import <WebRTC/WebRTC.h>

#ifndef ENPU_INTERNAL_CA_DER_B64
#define ENPU_INTERNAL_CA_DER_B64 @""
#endif
#ifndef ENPU_TRUSTED_SERVER_HOST
#define ENPU_TRUSTED_SERVER_HOST @""
#endif

NS_ASSUME_NONNULL_BEGIN

static BOOL enpuRtcEvaluateChallenge(NSURLAuthenticationChallenge *challenge, NSURLCredential * _Nullable * _Nullable outCred) {
    NSString *caB64 = ENPU_INTERNAL_CA_DER_B64;
    NSString *trustedHost = ENPU_TRUSTED_SERVER_HOST;
    if (caB64.length == 0 || trustedHost.length == 0) {
        return NO;
    }
    NSURLProtectionSpace *space = challenge.protectionSpace;
    if (![space.authenticationMethod isEqualToString:NSURLAuthenticationMethodServerTrust]) {
        return NO;
    }
    NSString *host = space.host.lowercaseString ?: @"";
    if (![host isEqualToString:trustedHost.lowercaseString]) {
        return NO;
    }
    SecTrustRef serverTrust = space.serverTrust;
    if (!serverTrust) {
        return NO;
    }
    NSData *derData = [[NSData alloc] initWithBase64EncodedString:caB64 options:0];
    if (!derData) {
        return NO;
    }
    SecCertificateRef caCert = SecCertificateCreateWithData(NULL, (__bridge CFDataRef)derData);
    if (!caCert) {
        return NO;
    }
    CFArrayRef anchors = CFArrayCreate(NULL, (const void **)&caCert, 1, &kCFTypeArrayCallBacks);
    SecTrustSetAnchorCertificates(serverTrust, anchors);
    SecTrustSetAnchorCertificatesOnly(serverTrust, false);
    BOOL ok = NO;
    if (@available(iOS 12.0, *)) {
        ok = SecTrustEvaluateWithError(serverTrust, NULL);
    } else {
        SecTrustResultType result = kSecTrustResultInvalid;
        ok = (SecTrustEvaluate(serverTrust, &result) == errSecSuccess) &&
             (result == kSecTrustResultUnspecified || result == kSecTrustResultProceed);
    }
    if (!ok) {
        SecTrustSetAnchorCertificates(serverTrust, NULL);
    }
    CFRelease(anchors);
    CFRelease(caCert);
    if (ok && outCred) {
        *outCred = [NSURLCredential credentialForTrust:serverTrust];
    }
    return ok;
}

static NSString * const kEnpuRtcGroupScriptHandlerName = @"enpuRtcBridge";

#pragma mark - 工具函数（加前缀避免与 AppDelegate.m 符号冲突）

static UIColor *enpuRtcColorHex(uint32_t hex, CGFloat alpha) {
    CGFloat r = (CGFloat)((hex >> 16) & 0xFF) / 255.0;
    CGFloat g = (CGFloat)((hex >> 8) & 0xFF) / 255.0;
    CGFloat b = (CGFloat)(hex & 0xFF) / 255.0;
    return [UIColor colorWithRed:r green:g blue:b alpha:alpha];
}

static NSString *enpuRtcQueryEncode(NSString *value) {
    if (value.length == 0) {
        return @"";
    }
    NSMutableCharacterSet *allowed = [[NSCharacterSet URLQueryAllowedCharacterSet] mutableCopy];
    [allowed removeCharactersInString:@"&=+#?/:@% "];
    return [value stringByAddingPercentEncodingWithAllowedCharacters:allowed] ?: @"";
}

static NSString *enpuRtcFormatDuration(NSInteger seconds) {
    NSInteger safeSec = MAX(0, seconds);
    NSInteger m = safeSec / 60;
    NSInteger s = safeSec % 60;
    return [NSString stringWithFormat:@"%02ld:%02ld", (long)m, (long)s];
}

static NSString *enpuRtcGenerateCallId(void) {
    long long tsMs = (long long)([[NSDate date] timeIntervalSince1970] * 1000.0);
    NSString *uuid = [[[NSUUID UUID] UUIDString] stringByReplacingOccurrencesOfString:@"-" withString:@""];
    NSString *shortRand = uuid.length >= 8 ? [uuid substringToIndex:8].lowercaseString : uuid.lowercaseString;
    return [NSString stringWithFormat:@"call_%lld_%@", tsMs, shortRand];
}

static UIImage *enpuRtcRenderPanelIcon(NSString *symbolName, CGFloat size, CGFloat cornerRadius, CGFloat symbolPointSize) {
    UIGraphicsImageRendererFormat *format = [UIGraphicsImageRendererFormat defaultFormat];
    format.opaque = NO;
    UIGraphicsImageRenderer *renderer = [[UIGraphicsImageRenderer alloc] initWithSize:CGSizeMake(size, size) format:format];
    return [renderer imageWithActions:^(UIGraphicsImageRendererContext * _Nonnull rendererContext) {
        CGRect rect = CGRectMake(0.0, 0.0, size, size);
        UIBezierPath *bgPath = [UIBezierPath bezierPathWithRoundedRect:rect cornerRadius:cornerRadius];
        [enpuRtcColorHex(0x4A90E2, 1.0) setFill];
        [bgPath fill];

        UIImageSymbolConfiguration *symConfig = [UIImageSymbolConfiguration configurationWithPointSize:symbolPointSize weight:UIImageSymbolWeightSemibold];
        UIImage *rawSym = [UIImage systemImageNamed:symbolName withConfiguration:symConfig];
        UIImage *sym = [rawSym imageWithTintColor:[UIColor whiteColor] renderingMode:UIImageRenderingModeAlwaysOriginal];
        if (sym) {
            CGSize symSize = sym.size;
            CGRect symRect = CGRectMake((size - symSize.width) * 0.5, (size - symSize.height) * 0.5, symSize.width, symSize.height);
            [sym drawInRect:symRect];
        }
    }];
}

static UIWindow * _Nullable enpuRtcKeyWindow(void) {
    for (UIScene *scene in [UIApplication sharedApplication].connectedScenes) {
        if (scene.activationState == UISceneActivationStateForegroundActive && [scene isKindOfClass:[UIWindowScene class]]) {
            UIWindowScene *windowScene = (UIWindowScene *)scene;
            for (UIWindow *window in windowScene.windows) {
                if (window.isKeyWindow && !window.isHidden) {
                    return window;
                }
            }
            if (windowScene.windows.firstObject) {
                return windowScene.windows.firstObject;
            }
        }
    }
    UIWindow *wkWin = [[WKApp shared] findWindow];
    if (wkWin) {
        return wkWin;
    }
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    return [UIApplication sharedApplication].keyWindow;
#pragma clang diagnostic pop
}

static UIViewController * _Nullable enpuRtcTopViewController(void) {
    UIWindow *win = enpuRtcKeyWindow();
    UIViewController *top = win.rootViewController;
    while (top.presentedViewController && !top.presentedViewController.isBeingDismissed) {
        top = top.presentedViewController;
    }
    return top ?: [WKNavigationManager shared].topViewController;
}

static void enpuRtcShowToast(NSString *text) {
    if (text.length == 0) {
        return;
    }
    dispatch_async(dispatch_get_main_queue(), ^{
        UIWindow *win = enpuRtcKeyWindow();
        if (!win) {
            return;
        }
        UILabel *label = [[UILabel alloc] init];
        label.text = text;
        label.textColor = [UIColor whiteColor];
        label.font = [UIFont systemFontOfSize:14.0 weight:UIFontWeightMedium];
        label.textAlignment = NSTextAlignmentCenter;
        label.numberOfLines = 2;

        UIView *container = [[UIView alloc] init];
        container.backgroundColor = enpuRtcColorHex(0x15253A, 0.92);
        container.layer.cornerRadius = 18.0;
        container.layer.borderWidth = 0.8;
        container.layer.borderColor = enpuRtcColorHex(0x4A90E2, 0.5).CGColor;
        container.alpha = 0.0;
        container.userInteractionEnabled = NO;

        CGFloat maxW = MIN(win.bounds.size.width - 64.0, 300.0);
        CGSize textSize = [label sizeThatFits:CGSizeMake(maxW - 32.0, 60.0)];
        CGFloat boxW = textSize.width + 32.0;
        CGFloat boxH = textSize.height + 20.0;
        CGFloat bottomInset = win.safeAreaInsets.bottom;
        container.frame = CGRectMake((win.bounds.size.width - boxW) * 0.5,
                                     win.bounds.size.height - bottomInset - boxH - 92.0,
                                     boxW,
                                     boxH);
        label.frame = CGRectMake(16.0, 10.0, textSize.width, textSize.height);
        [container addSubview:label];
        [win addSubview:container];

        [UIView animateWithDuration:0.22 animations:^{
            container.alpha = 1.0;
        } completion:^(BOOL finished) {
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(2.2 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
                [UIView animateWithDuration:0.25 animations:^{
                    container.alpha = 0.0;
                } completion:^(BOOL done) {
                    [container removeFromSuperview];
                }];
            });
        }];
    });
}

#pragma mark - 聊天输入栏功能项（单聊直达语音/视频通话）

@interface EnpuRtcFuncItem : WKPanelDefaultFuncItem

@property (nonatomic, assign) BOOL isVideo;

- (instancetype)initWithVideo:(BOOL)isVideo sort:(NSInteger)sort;

@end

@implementation EnpuRtcFuncItem

- (instancetype)initWithVideo:(BOOL)isVideo sort:(NSInteger)sort {
    self = [super init];
    if (self) {
        _isVideo = isVideo;
        self.sort = sort;
        self.channelType = WK_PERSON;
    }
    return self;
}

- (NSString *)sid {
    return self.isVideo ? @"apm.enpu.videocall" : @"apm.enpu.voicecall";
}

- (NSString *)title {
    return self.isVideo ? @"视频通话" : @"语音通话";
}

- (UIImage *)itemIcon {
    return enpuRtcRenderPanelIcon(self.isVideo ? @"video.fill" : @"phone.fill", 28.0, 7.0, 14.0);
}

- (BOOL)support:(id<WKConversationContext>)context {
    if (!context || !context.channel) {
        return NO;
    }
    return context.channel.channelType == WK_PERSON || context.channel.channelType == WK_GROUP;
}

- (void)onPressed:(UIButton *)btn {
    id<WKConversationContext> ctx = self.inputPanel.conversationContext;
    if (ctx) {
        [[EnpuRtcManager shared] startCallWithContext:ctx isVideo:self.isVideo];
    }
}

@end

#pragma mark - 全屏通话界面（方案B · 深蓝雾光配色）

@protocol EnpuCallViewControllerDelegate <NSObject>
- (void)enpuCallVCDidTapAccept;
- (void)enpuCallVCDidTapReject;
- (void)enpuCallVCDidTapHangup;
- (void)enpuCallVCDidTapToggleMute;
- (void)enpuCallVCDidTapToggleSpeaker;
- (void)enpuCallVCDidTapSwitchCamera;
@end

@interface EnpuCallViewController : UIViewController

@property (nonatomic, weak, nullable) id<EnpuCallViewControllerDelegate> delegate;
@property (nonatomic, strong, readonly) RTC_OBJC_TYPE(RTCMTLVideoView) *remoteVideoView;
@property (nonatomic, strong, readonly) RTC_OBJC_TYPE(RTCMTLVideoView) *localVideoView;

- (void)updateWithState:(EnpuRtcCallState)state
                isVideo:(BOOL)isVideo
               peerName:(NSString *)peerName
             peerAvatar:(NSString *)peerAvatar
             elapsedSec:(NSInteger)elapsedSec
                  muted:(BOOL)muted
              speakerOn:(BOOL)speakerOn
              errorText:(nullable NSString *)errorText;

@end

@interface EnpuCallViewController ()

@property (nonatomic, strong, readwrite) RTC_OBJC_TYPE(RTCMTLVideoView) *remoteVideoView;
@property (nonatomic, strong, readwrite) RTC_OBJC_TYPE(RTCMTLVideoView) *localVideoView;
@property (nonatomic, strong) UIView *topScrimView;
@property (nonatomic, strong) UIView *bottomScrimView;
@property (nonatomic, strong) UIView *avatarContainer;
@property (nonatomic, strong) UIImageView *avatarImageView;
@property (nonatomic, strong) UILabel *avatarInitialLabel;
@property (nonatomic, strong) UILabel *peerNameLabel;
@property (nonatomic, strong) UILabel *statusLabel;
@property (nonatomic, strong) UILabel *errorLabel;

@property (nonatomic, strong) UIView *incomingBar;
@property (nonatomic, strong) UIButton *rejectButton;
@property (nonatomic, strong) UILabel *rejectCaption;
@property (nonatomic, strong) UIButton *acceptButton;
@property (nonatomic, strong) UILabel *acceptCaption;

@property (nonatomic, strong) UIView *activeBar;
@property (nonatomic, strong) UIButton *muteButton;
@property (nonatomic, strong) UILabel *muteCaption;
@property (nonatomic, strong) UIButton *switchCamButton;
@property (nonatomic, strong) UILabel *switchCamCaption;
@property (nonatomic, strong) UIButton *speakerButton;
@property (nonatomic, strong) UILabel *speakerCaption;
@property (nonatomic, strong) UIButton *hangupButton;
@property (nonatomic, strong) UILabel *hangupCaption;

@property (nonatomic, assign) EnpuRtcCallState currentState;
@property (nonatomic, assign) BOOL currentIsVideo;
@property (nonatomic, copy) NSString *loadedAvatarUrl;

@end

@implementation EnpuCallViewController

- (UIStatusBarStyle)preferredStatusBarStyle {
    return UIStatusBarStyleLightContent;
}

- (UIInterfaceOrientationMask)supportedInterfaceOrientations {
    return UIInterfaceOrientationMaskPortrait;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = enpuRtcColorHex(0x15253A, 1.0);

    self.remoteVideoView = [[RTC_OBJC_TYPE(RTCMTLVideoView) alloc] initWithFrame:self.view.bounds];
    self.remoteVideoView.videoContentMode = UIViewContentModeScaleAspectFill;
    self.remoteVideoView.backgroundColor = enpuRtcColorHex(0x15253A, 1.0);
    self.remoteVideoView.hidden = YES;
    [self.view addSubview:self.remoteVideoView];

    self.topScrimView = [[UIView alloc] init];
    self.topScrimView.backgroundColor = [UIColor colorWithWhite:0.0 alpha:0.28];
    self.topScrimView.userInteractionEnabled = NO;
    [self.view addSubview:self.topScrimView];

    self.bottomScrimView = [[UIView alloc] init];
    self.bottomScrimView.backgroundColor = [UIColor colorWithWhite:0.0 alpha:0.36];
    self.bottomScrimView.userInteractionEnabled = NO;
    [self.view addSubview:self.bottomScrimView];

    self.localVideoView = [[RTC_OBJC_TYPE(RTCMTLVideoView) alloc] initWithFrame:CGRectZero];
    self.localVideoView.videoContentMode = UIViewContentModeScaleAspectFill;
    self.localVideoView.backgroundColor = enpuRtcColorHex(0x0E1A2B, 1.0);
    self.localVideoView.layer.cornerRadius = 14.0;
    self.localVideoView.layer.masksToBounds = YES;
    self.localVideoView.layer.borderWidth = 1.5;
    self.localVideoView.layer.borderColor = [UIColor colorWithWhite:1.0 alpha:0.35].CGColor;
    self.localVideoView.hidden = YES;
    [self.view addSubview:self.localVideoView];

    self.avatarContainer = [[UIView alloc] init];
    self.avatarContainer.backgroundColor = enpuRtcColorHex(0x4A90E2, 1.0);
    self.avatarContainer.layer.cornerRadius = 46.0;
    self.avatarContainer.layer.masksToBounds = YES;
    self.avatarContainer.layer.borderWidth = 2.5;
    self.avatarContainer.layer.borderColor = enpuRtcColorHex(0x8AC0FF, 0.55).CGColor;
    [self.view addSubview:self.avatarContainer];

    self.avatarInitialLabel = [[UILabel alloc] init];
    self.avatarInitialLabel.textColor = [UIColor whiteColor];
    self.avatarInitialLabel.font = [UIFont systemFontOfSize:34.0 weight:UIFontWeightSemibold];
    self.avatarInitialLabel.textAlignment = NSTextAlignmentCenter;
    [self.avatarContainer addSubview:self.avatarInitialLabel];

    self.avatarImageView = [[UIImageView alloc] init];
    self.avatarImageView.contentMode = UIViewContentModeScaleAspectFill;
    self.avatarImageView.clipsToBounds = YES;
    [self.avatarContainer addSubview:self.avatarImageView];

    self.peerNameLabel = [[UILabel alloc] init];
    self.peerNameLabel.textColor = [UIColor whiteColor];
    self.peerNameLabel.font = [UIFont systemFontOfSize:24.0 weight:UIFontWeightSemibold];
    self.peerNameLabel.textAlignment = NSTextAlignmentCenter;
    [self.view addSubview:self.peerNameLabel];

    self.statusLabel = [[UILabel alloc] init];
    self.statusLabel.textColor = enpuRtcColorHex(0xCBE0F8, 1.0);
    self.statusLabel.font = [UIFont monospacedDigitSystemFontOfSize:15.0 weight:UIFontWeightRegular];
    self.statusLabel.textAlignment = NSTextAlignmentCenter;
    [self.view addSubview:self.statusLabel];

    self.errorLabel = [[UILabel alloc] init];
    self.errorLabel.textColor = [UIColor whiteColor];
    self.errorLabel.backgroundColor = enpuRtcColorHex(0xEF4444, 0.85);
    self.errorLabel.font = [UIFont systemFontOfSize:13.0 weight:UIFontWeightMedium];
    self.errorLabel.textAlignment = NSTextAlignmentCenter;
    self.errorLabel.layer.cornerRadius = 12.0;
    self.errorLabel.layer.masksToBounds = YES;
    self.errorLabel.hidden = YES;
    [self.view addSubview:self.errorLabel];

    [self buildIncomingBar];
    [self buildActiveBar];
}

- (UIButton *)makeCircleButtonWithSymbol:(NSString *)symbol
                                    size:(CGFloat)size
                                 bgColor:(UIColor *)bgColor
                               tintColor:(UIColor *)tintColor
                                  action:(SEL)action {
    UIButton *btn = [UIButton buttonWithType:UIButtonTypeSystem];
    btn.frame = CGRectMake(0.0, 0.0, size, size);
    btn.backgroundColor = bgColor;
    btn.tintColor = tintColor;
    btn.layer.cornerRadius = size * 0.5;
    btn.layer.masksToBounds = YES;
    UIImageSymbolConfiguration *cfg = [UIImageSymbolConfiguration configurationWithPointSize:size * 0.40 weight:UIImageSymbolWeightSemibold];
    UIImage *img = [UIImage systemImageNamed:symbol withConfiguration:cfg];
    [btn setImage:img forState:UIControlStateNormal];
    [btn addTarget:self action:action forControlEvents:UIControlEventTouchUpInside];
    return btn;
}

- (UILabel *)makeCaptionLabel:(NSString *)text {
    UILabel *lbl = [[UILabel alloc] init];
    lbl.text = text;
    lbl.textColor = enpuRtcColorHex(0xE6F0FA, 0.92);
    lbl.font = [UIFont systemFontOfSize:12.0 weight:UIFontWeightMedium];
    lbl.textAlignment = NSTextAlignmentCenter;
    return lbl;
}

- (void)buildIncomingBar {
    self.incomingBar = [[UIView alloc] init];
    self.incomingBar.hidden = YES;
    [self.view addSubview:self.incomingBar];

    self.rejectButton = [self makeCircleButtonWithSymbol:@"phone.down.fill"
                                                    size:68.0
                                                 bgColor:enpuRtcColorHex(0xEF4444, 1.0)
                                               tintColor:[UIColor whiteColor]
                                                  action:@selector(handleRejectTap)];
    self.rejectCaption = [self makeCaptionLabel:@"拒绝"];
    [self.incomingBar addSubview:self.rejectButton];
    [self.incomingBar addSubview:self.rejectCaption];

    self.acceptButton = [self makeCircleButtonWithSymbol:@"phone.fill"
                                                    size:68.0
                                                 bgColor:enpuRtcColorHex(0x22C55E, 1.0)
                                               tintColor:[UIColor whiteColor]
                                                  action:@selector(handleAcceptTap)];
    self.acceptCaption = [self makeCaptionLabel:@"接听"];
    [self.incomingBar addSubview:self.acceptButton];
    [self.incomingBar addSubview:self.acceptCaption];
}

- (void)buildActiveBar {
    self.activeBar = [[UIView alloc] init];
    self.activeBar.hidden = YES;
    [self.view addSubview:self.activeBar];

    UIColor *ctrlBg = enpuRtcColorHex(0x233852, 0.88);
    self.muteButton = [self makeCircleButtonWithSymbol:@"mic.fill"
                                                  size:56.0
                                               bgColor:ctrlBg
                                             tintColor:[UIColor whiteColor]
                                                action:@selector(handleMuteTap)];
    self.muteCaption = [self makeCaptionLabel:@"静音"];
    [self.activeBar addSubview:self.muteButton];
    [self.activeBar addSubview:self.muteCaption];

    self.switchCamButton = [self makeCircleButtonWithSymbol:@"camera.rotate.fill"
                                                       size:56.0
                                                    bgColor:ctrlBg
                                                  tintColor:[UIColor whiteColor]
                                                     action:@selector(handleSwitchCameraTap)];
    self.switchCamCaption = [self makeCaptionLabel:@"翻转镜头"];
    [self.activeBar addSubview:self.switchCamButton];
    [self.activeBar addSubview:self.switchCamCaption];

    self.speakerButton = [self makeCircleButtonWithSymbol:@"speaker.wave.2.fill"
                                                     size:56.0
                                                  bgColor:ctrlBg
                                                tintColor:[UIColor whiteColor]
                                                   action:@selector(handleSpeakerTap)];
    self.speakerCaption = [self makeCaptionLabel:@"扬声器"];
    [self.activeBar addSubview:self.speakerButton];
    [self.activeBar addSubview:self.speakerCaption];

    self.hangupButton = [self makeCircleButtonWithSymbol:@"phone.down.fill"
                                                    size:68.0
                                                 bgColor:enpuRtcColorHex(0xEF4444, 1.0)
                                               tintColor:[UIColor whiteColor]
                                                  action:@selector(handleHangupTap)];
    self.hangupCaption = [self makeCaptionLabel:@"挂断"];
    [self.activeBar addSubview:self.hangupButton];
    [self.activeBar addSubview:self.hangupCaption];
}

- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    CGRect bounds = self.view.bounds;
    UIEdgeInsets safe = self.view.safeAreaInsets;
    CGFloat w = bounds.size.width;
    CGFloat h = bounds.size.height;

    self.remoteVideoView.frame = bounds;
    self.topScrimView.frame = CGRectMake(0.0, 0.0, w, safe.top + 140.0);
    self.bottomScrimView.frame = CGRectMake(0.0, h - safe.bottom - 220.0, w, safe.bottom + 220.0);

    // 右上角本地小窗
    CGFloat pipW = 104.0;
    CGFloat pipH = 148.0;
    self.localVideoView.frame = CGRectMake(w - pipW - 16.0, safe.top + 16.0, pipW, pipH);

    // 头像与名称位置：视频接通时上移到顶部，其余状态居中偏上
    BOOL compactHeader = (self.currentIsVideo && self.currentState == EnpuRtcCallStateConnected);
    if (compactHeader) {
        self.avatarContainer.hidden = YES;
        self.peerNameLabel.frame = CGRectMake(20.0, safe.top + 20.0, w - pipW - 44.0, 30.0);
        self.peerNameLabel.textAlignment = NSTextAlignmentLeft;
        self.statusLabel.frame = CGRectMake(20.0, safe.top + 54.0, w - pipW - 44.0, 22.0);
        self.statusLabel.textAlignment = NSTextAlignmentLeft;
    } else {
        self.avatarContainer.hidden = NO;
        CGFloat avatarSize = 92.0;
        CGFloat avatarY = safe.top + MAX(78.0, h * 0.14);
        self.avatarContainer.frame = CGRectMake((w - avatarSize) * 0.5, avatarY, avatarSize, avatarSize);
        self.avatarInitialLabel.frame = self.avatarContainer.bounds;
        self.avatarImageView.frame = self.avatarContainer.bounds;
        self.peerNameLabel.frame = CGRectMake(24.0, CGRectGetMaxY(self.avatarContainer.frame) + 18.0, w - 48.0, 32.0);
        self.peerNameLabel.textAlignment = NSTextAlignmentCenter;
        self.statusLabel.frame = CGRectMake(24.0, CGRectGetMaxY(self.peerNameLabel.frame) + 8.0, w - 48.0, 24.0);
        self.statusLabel.textAlignment = NSTextAlignmentCenter;
    }

    self.errorLabel.frame = CGRectMake(32.0, h - safe.bottom - 246.0, w - 64.0, 30.0);

    // 来电双按钮栏
    CGFloat incomingH = 110.0;
    self.incomingBar.frame = CGRectMake(0.0, h - safe.bottom - incomingH - 28.0, w, incomingH);
    CGFloat colOffset = MIN(96.0, w * 0.24);
    CGFloat centerX = w * 0.5;
    self.rejectButton.center = CGPointMake(centerX - colOffset, 36.0);
    self.rejectCaption.frame = CGRectMake(self.rejectButton.center.x - 40.0, CGRectGetMaxY(self.rejectButton.frame) + 8.0, 80.0, 18.0);
    self.acceptButton.center = CGPointMake(centerX + colOffset, 36.0);
    self.acceptCaption.frame = CGRectMake(self.acceptButton.center.x - 40.0, CGRectGetMaxY(self.acceptButton.frame) + 8.0, 80.0, 18.0);

    // 呼叫/通话中控制栏
    CGFloat activeH = 196.0;
    self.activeBar.frame = CGRectMake(0.0, h - safe.bottom - activeH - 20.0, w, activeH);
    if (self.currentIsVideo) {
        self.switchCamButton.hidden = NO;
        self.switchCamCaption.hidden = NO;
        CGFloat spacing = MIN(104.0, w * 0.27);
        self.muteButton.center = CGPointMake(centerX - spacing, 32.0);
        self.switchCamButton.center = CGPointMake(centerX, 32.0);
        self.speakerButton.center = CGPointMake(centerX + spacing, 32.0);
    } else {
        self.switchCamButton.hidden = YES;
        self.switchCamCaption.hidden = YES;
        CGFloat spacing = MIN(88.0, w * 0.22);
        self.muteButton.center = CGPointMake(centerX - spacing, 32.0);
        self.speakerButton.center = CGPointMake(centerX + spacing, 32.0);
    }
    self.muteCaption.frame = CGRectMake(self.muteButton.center.x - 40.0, CGRectGetMaxY(self.muteButton.frame) + 6.0, 80.0, 18.0);
    self.switchCamCaption.frame = CGRectMake(self.switchCamButton.center.x - 44.0, CGRectGetMaxY(self.switchCamButton.frame) + 6.0, 88.0, 18.0);
    self.speakerCaption.frame = CGRectMake(self.speakerButton.center.x - 40.0, CGRectGetMaxY(self.speakerButton.frame) + 6.0, 80.0, 18.0);

    self.hangupButton.center = CGPointMake(centerX, 134.0);
    self.hangupCaption.frame = CGRectMake(centerX - 40.0, CGRectGetMaxY(self.hangupButton.frame) + 8.0, 80.0, 18.0);
}

- (void)updateWithState:(EnpuRtcCallState)state
                isVideo:(BOOL)isVideo
               peerName:(NSString *)peerName
             peerAvatar:(NSString *)peerAvatar
             elapsedSec:(NSInteger)elapsedSec
                  muted:(BOOL)muted
              speakerOn:(BOOL)speakerOn
              errorText:(nullable NSString *)errorText {
    [self loadViewIfNeeded];
    self.currentState = state;
    self.currentIsVideo = isVideo;

    NSString *displayName = peerName.length > 0 ? peerName : @"同事";
    self.peerNameLabel.text = displayName;
    self.avatarInitialLabel.text = displayName.length > 0 ? [displayName substringToIndex:1] : @"恩";

    if (peerAvatar.length > 0 && ![peerAvatar isEqualToString:self.loadedAvatarUrl]) {
        self.loadedAvatarUrl = peerAvatar;
        NSURL *avatarURL = [NSURL URLWithString:peerAvatar];
        if (avatarURL) {
            [self.avatarImageView sd_setImageWithURL:avatarURL];
        }
    } else if (peerAvatar.length == 0) {
        self.loadedAvatarUrl = @"";
        self.avatarImageView.image = nil;
    }

    NSString *statusStr = @"";
    switch (state) {
        case EnpuRtcCallStateCalling:
            statusStr = isVideo ? @"正在呼叫视频通话..." : @"正在呼叫语音通话...";
            break;
        case EnpuRtcCallStateIncoming:
            statusStr = isVideo ? @"邀请您进行视频通话" : @"邀请您进行语音通话";
            break;
        case EnpuRtcCallStateConnecting:
            statusStr = @"正在建立加密连接...";
            break;
        case EnpuRtcCallStateConnected:
            statusStr = enpuRtcFormatDuration(elapsedSec);
            break;
        case EnpuRtcCallStateIdle:
            statusStr = @"";
            break;
    }
    self.statusLabel.text = statusStr;

    BOOL showRemoteVideo = isVideo && (state == EnpuRtcCallStateConnected || state == EnpuRtcCallStateConnecting);
    BOOL showLocalVideo = isVideo && (state == EnpuRtcCallStateCalling || state == EnpuRtcCallStateConnecting || state == EnpuRtcCallStateConnected);
    self.remoteVideoView.hidden = !showRemoteVideo;
    self.localVideoView.hidden = !showLocalVideo;
    self.topScrimView.hidden = !showRemoteVideo;
    self.bottomScrimView.hidden = !showRemoteVideo;

    self.incomingBar.hidden = (state != EnpuRtcCallStateIncoming);
    self.activeBar.hidden = (state == EnpuRtcCallStateIncoming || state == EnpuRtcCallStateIdle);

    UIImageSymbolConfiguration *acceptCfg = [UIImageSymbolConfiguration configurationWithPointSize:27.0 weight:UIImageSymbolWeightSemibold];
    [self.acceptButton setImage:[UIImage systemImageNamed:(isVideo ? @"video.fill" : @"phone.fill") withConfiguration:acceptCfg] forState:UIControlStateNormal];

    UIImageSymbolConfiguration *ctrlCfg = [UIImageSymbolConfiguration configurationWithPointSize:22.0 weight:UIImageSymbolWeightSemibold];
    [self.muteButton setImage:[UIImage systemImageNamed:(muted ? @"mic.slash.fill" : @"mic.fill") withConfiguration:ctrlCfg] forState:UIControlStateNormal];
    self.muteButton.backgroundColor = muted ? [UIColor whiteColor] : enpuRtcColorHex(0x233852, 0.88);
    self.muteButton.tintColor = muted ? enpuRtcColorHex(0x15253A, 1.0) : [UIColor whiteColor];
    self.muteCaption.text = muted ? @"已静音" : @"静音";

    [self.speakerButton setImage:[UIImage systemImageNamed:(speakerOn ? @"speaker.wave.2.fill" : @"speaker.fill") withConfiguration:ctrlCfg] forState:UIControlStateNormal];
    self.speakerButton.backgroundColor = speakerOn ? enpuRtcColorHex(0x4A90E2, 1.0) : enpuRtcColorHex(0x233852, 0.88);
    self.speakerButton.tintColor = [UIColor whiteColor];
    self.speakerCaption.text = speakerOn ? @"扬声器" : @"听筒";

    if (errorText.length > 0) {
        self.errorLabel.text = errorText;
        self.errorLabel.hidden = NO;
    } else {
        self.errorLabel.hidden = YES;
    }

    [self.view setNeedsLayout];
}

- (void)handleAcceptTap {
    [self.delegate enpuCallVCDidTapAccept];
}

- (void)handleRejectTap {
    [self.delegate enpuCallVCDidTapReject];
}

- (void)handleHangupTap {
    [self.delegate enpuCallVCDidTapHangup];
}

- (void)handleMuteTap {
    [self.delegate enpuCallVCDidTapToggleMute];
}

- (void)handleSpeakerTap {
    [self.delegate enpuCallVCDidTapToggleSpeaker];
}

- (void)handleSwitchCameraTap {
    [self.delegate enpuCallVCDidTapSwitchCamera];
}

@end

#pragma mark - 多人会议室弱引用脚本桥接、选人控制器与 WKWebView 容器（EnpuRtcGroup 前缀避免 Unity Build 符号冲突）

@interface EnpuRtcGroupWeakScriptProxy : NSObject <WKScriptMessageHandler>
@property (nonatomic, weak, nullable) id<WKScriptMessageHandler> target;
- (instancetype)initWithTarget:(id<WKScriptMessageHandler>)target;
@end

@implementation EnpuRtcGroupWeakScriptProxy

- (instancetype)initWithTarget:(id<WKScriptMessageHandler>)target {
    self = [super init];
    if (self) {
        _target = target;
    }
    return self;
}

- (void)userContentController:(WKUserContentController *)userContentController
      didReceiveScriptMessage:(WKScriptMessage *)message {
    [self.target userContentController:userContentController didReceiveScriptMessage:message];
}

@end

@interface EnpuRtcGroupMemberPickerVC : UIViewController <UITableViewDataSource, UITableViewDelegate, UISearchBarDelegate>

@property (nonatomic, copy) NSString *groupNo;
@property (nonatomic, copy) NSString *groupName;
@property (nonatomic, assign) BOOL isVideo;
@property (nonatomic, copy) NSArray<NSDictionary *> *allMembers;
@property (nonatomic, copy) NSArray<NSDictionary *> *filteredMembers;
@property (nonatomic, strong) NSMutableSet<NSString *> *selectedUids;
@property (nonatomic, copy, nullable) void (^onConfirm)(NSArray<NSString *> *selectedUids);

@property (nonatomic, strong) UIView *headerBar;
@property (nonatomic, strong) UISearchBar *searchBar;
@property (nonatomic, strong) UITableView *tableView;
@property (nonatomic, strong) UIButton *confirmButton;

- (instancetype)initWithGroupNo:(NSString *)groupNo
                      groupName:(NSString *)groupName
                        isVideo:(BOOL)isVideo
                        members:(NSArray<NSDictionary *> *)members;

@end

@implementation EnpuRtcGroupMemberPickerVC

- (instancetype)initWithGroupNo:(NSString *)groupNo
                      groupName:(NSString *)groupName
                        isVideo:(BOOL)isVideo
                        members:(NSArray<NSDictionary *> *)members {
    self = [super init];
    if (self) {
        _groupNo = [groupNo copy];
        _groupName = [groupName copy];
        _isVideo = isVideo;
        _allMembers = [members copy] ?: @[];
        _filteredMembers = _allMembers;
        _selectedUids = [NSMutableSet set];
        for (NSDictionary *m in _allMembers) {
            BOOL online = [m[@"online"] boolValue];
            BOOL inRoom = [m[@"inRoom"] boolValue];
            NSString *u = [m[@"uid"] isKindOfClass:[NSString class]] ? m[@"uid"] : @"";
            if (online && !inRoom && u.length > 0 && _selectedUids.count < 12) {
                [_selectedUids addObject:u];
            }
        }
    }
    return self;
}

- (UIStatusBarStyle)preferredStatusBarStyle {
    return UIStatusBarStyleLightContent;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = enpuRtcColorHex(0xEFF3F8, 1.0);

    self.headerBar = [[UIView alloc] init];
    self.headerBar.backgroundColor = enpuRtcColorHex(0x4A90E2, 1.0);
    [self.view addSubview:self.headerBar];

    UIButton *cancelBtn = [UIButton buttonWithType:UIButtonTypeSystem];
    [cancelBtn setTitle:@"取消" forState:UIControlStateNormal];
    [cancelBtn setTitleColor:[UIColor whiteColor] forState:UIControlStateNormal];
    cancelBtn.titleLabel.font = [UIFont systemFontOfSize:15.0 weight:UIFontWeightMedium];
    cancelBtn.tag = 2101;
    [cancelBtn addTarget:self action:@selector(handleCancelTap) forControlEvents:UIControlEventTouchUpInside];
    [self.headerBar addSubview:cancelBtn];

    UILabel *titleLbl = [[UILabel alloc] init];
    titleLbl.text = self.isVideo ? @"发起群视频" : @"发起群语音";
    titleLbl.textColor = [UIColor whiteColor];
    titleLbl.font = [UIFont systemFontOfSize:17.0 weight:UIFontWeightSemibold];
    titleLbl.textAlignment = NSTextAlignmentCenter;
    titleLbl.tag = 2102;
    [self.headerBar addSubview:titleLbl];

    UIButton *selectAllBtn = [UIButton buttonWithType:UIButtonTypeSystem];
    [selectAllBtn setTitle:@"全选" forState:UIControlStateNormal];
    [selectAllBtn setTitleColor:[UIColor whiteColor] forState:UIControlStateNormal];
    selectAllBtn.titleLabel.font = [UIFont systemFontOfSize:15.0 weight:UIFontWeightMedium];
    selectAllBtn.tag = 2103;
    [selectAllBtn addTarget:self action:@selector(handleSelectAllTap) forControlEvents:UIControlEventTouchUpInside];
    [self.headerBar addSubview:selectAllBtn];

    self.searchBar = [[UISearchBar alloc] init];
    self.searchBar.placeholder = @"搜索群成员姓名...";
    self.searchBar.delegate = self;
    self.searchBar.searchBarStyle = UISearchBarStyleMinimal;
    [self.view addSubview:self.searchBar];

    self.tableView = [[UITableView alloc] initWithFrame:CGRectZero style:UITableViewStylePlain];
    self.tableView.dataSource = self;
    self.tableView.delegate = self;
    self.tableView.backgroundColor = [UIColor whiteColor];
    self.tableView.rowHeight = 54.0;
    [self.view addSubview:self.tableView];

    self.confirmButton = [UIButton buttonWithType:UIButtonTypeSystem];
    self.confirmButton.backgroundColor = enpuRtcColorHex(0x4A90E2, 1.0);
    [self.confirmButton setTitleColor:[UIColor whiteColor] forState:UIControlStateNormal];
    self.confirmButton.titleLabel.font = [UIFont systemFontOfSize:16.0 weight:UIFontWeightSemibold];
    self.confirmButton.layer.cornerRadius = 11.0;
    [self.confirmButton addTarget:self action:@selector(handleConfirmTap) forControlEvents:UIControlEventTouchUpInside];
    [self.view addSubview:self.confirmButton];

    [self refreshConfirmTitle];
}

- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    CGFloat w = self.view.bounds.size.width;
    CGFloat h = self.view.bounds.size.height;
    UIEdgeInsets safe = self.view.safeAreaInsets;
    CGFloat barH = safe.top + 48.0;

    self.headerBar.frame = CGRectMake(0.0, 0.0, w, barH);
    [self.headerBar viewWithTag:2101].frame = CGRectMake(12.0, safe.top + 6.0, 56.0, 36.0);
    [self.headerBar viewWithTag:2102].frame = CGRectMake(76.0, safe.top + 6.0, w - 152.0, 36.0);
    [self.headerBar viewWithTag:2103].frame = CGRectMake(w - 68.0, safe.top + 6.0, 56.0, 36.0);

    self.searchBar.frame = CGRectMake(8.0, barH + 4.0, w - 16.0, 44.0);
    CGFloat footerH = safe.bottom + 68.0;
    CGFloat tableTop = CGRectGetMaxY(self.searchBar.frame) + 4.0;
    self.tableView.frame = CGRectMake(0.0, tableTop, w, MAX(0.0, h - tableTop - footerH));
    self.confirmButton.frame = CGRectMake(16.0, h - safe.bottom - 56.0, w - 32.0, 44.0);
}

- (void)refreshConfirmTitle {
    NSString *lbl = self.isVideo ? @"发起群视频" : @"发起群语音";
    [self.confirmButton setTitle:[NSString stringWithFormat:@"%@（已选 %lu 人）", lbl, (unsigned long)self.selectedUids.count]
                        forState:UIControlStateNormal];
}

- (void)handleCancelTap {
    [self dismissViewControllerAnimated:YES completion:nil];
}

- (void)handleSelectAllTap {
    NSMutableArray<NSString *> *selectable = [NSMutableArray array];
    for (NSDictionary *m in self.filteredMembers) {
        if ([m[@"inRoom"] boolValue]) continue;
        NSString *u = [m[@"uid"] isKindOfClass:[NSString class]] ? m[@"uid"] : @"";
        if (u.length > 0) [selectable addObject:u];
    }
    if (self.selectedUids.count >= selectable.count && selectable.count > 0) {
        [self.selectedUids removeAllObjects];
    } else {
        [self.selectedUids removeAllObjects];
        for (NSString *u in selectable) {
            if (self.selectedUids.count >= 24) break;
            [self.selectedUids addObject:u];
        }
    }
    [self.tableView reloadData];
    [self refreshConfirmTitle];
}

- (void)handleConfirmTap {
    NSArray<NSString *> *picked = [self.selectedUids allObjects];
    void (^cb)(NSArray<NSString *> *) = self.onConfirm;
    [self dismissViewControllerAnimated:YES completion:^{
        if (cb) {
            cb(picked);
        }
    }];
}

- (void)searchBar:(UISearchBar *)searchBar textDidChange:(NSString *)searchText {
    NSString *kw = [searchText stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]].lowercaseString;
    if (kw.length == 0) {
        self.filteredMembers = self.allMembers;
    } else {
        NSMutableArray *arr = [NSMutableArray array];
        for (NSDictionary *m in self.allMembers) {
            NSString *name = [m[@"name"] isKindOfClass:[NSString class]] ? [m[@"name"] lowercaseString] : @"";
            NSString *uid = [m[@"uid"] isKindOfClass:[NSString class]] ? [m[@"uid"] lowercaseString] : @"";
            if ([name containsString:kw] || [uid containsString:kw]) {
                [arr addObject:m];
            }
        }
        self.filteredMembers = arr;
    }
    [self.tableView reloadData];
}

- (NSInteger)tableView:(UITableView *)tableView numberOfRowsInSection:(NSInteger)section {
    return (NSInteger)self.filteredMembers.count;
}

- (UITableViewCell *)tableView:(UITableView *)tableView cellForRowAtIndexPath:(NSIndexPath *)indexPath {
    static NSString *cellId = @"enpuRtcGroupMemberCell";
    UITableViewCell *cell = [tableView dequeueReusableCellWithIdentifier:cellId];
    if (!cell) {
        cell = [[UITableViewCell alloc] initWithStyle:UITableViewCellStyleSubtitle reuseIdentifier:cellId];
        cell.selectionStyle = UITableViewCellSelectionStyleNone;
    }
    NSDictionary *m = self.filteredMembers[(NSUInteger)indexPath.row];
    NSString *u = [m[@"uid"] isKindOfClass:[NSString class]] ? m[@"uid"] : @"";
    NSString *name = [m[@"name"] isKindOfClass:[NSString class]] ? m[@"name"] : u;
    BOOL online = [m[@"online"] boolValue];
    BOOL inRoom = [m[@"inRoom"] boolValue];
    cell.textLabel.text = name;
    cell.detailTextLabel.text = inRoom ? @"已在通话中" : (online ? @"● 在线" : @"离线");
    cell.detailTextLabel.textColor = online ? enpuRtcColorHex(0x16A34A, 1.0) : enpuRtcColorHex(0x64748B, 1.0);
    cell.accessoryType = (inRoom || [self.selectedUids containsObject:u])
        ? UITableViewCellAccessoryCheckmark
        : UITableViewCellAccessoryNone;
    cell.tintColor = enpuRtcColorHex(0x4A90E2, 1.0);
    return cell;
}

- (void)tableView:(UITableView *)tableView didSelectRowAtIndexPath:(NSIndexPath *)indexPath {
    NSDictionary *m = self.filteredMembers[(NSUInteger)indexPath.row];
    if ([m[@"inRoom"] boolValue]) return;
    NSString *u = [m[@"uid"] isKindOfClass:[NSString class]] ? m[@"uid"] : @"";
    if (u.length == 0) return;
    if ([self.selectedUids containsObject:u]) {
        [self.selectedUids removeObject:u];
    } else if (self.selectedUids.count < 24) {
        [self.selectedUids addObject:u];
    }
    [tableView reloadRowsAtIndexPaths:@[indexPath] withRowAnimation:UITableViewRowAnimationNone];
    [self refreshConfirmTitle];
}

@end

@interface EnpuRtcGroupCallVC : UIViewController <WKScriptMessageHandler, WKUIDelegate, WKNavigationDelegate>

@property (nonatomic, copy) NSString *roomId;
@property (nonatomic, copy) NSString *channelId;
@property (nonatomic, copy) NSString *groupName;
@property (nonatomic, copy) NSString *callerName;
@property (nonatomic, assign) BOOL isVideo;
@property (nonatomic, assign) BOOL isIncoming;
@property (nonatomic, assign) NSInteger participantCount;
@property (nonatomic, assign) BOOL inRoomMode;

@property (nonatomic, strong, nullable) UIView *ringingLayer;
@property (nonatomic, strong, nullable) WKWebView *webView;
@property (nonatomic, copy, nullable) void (^onReject)(NSString *roomId);
@property (nonatomic, copy, nullable) void (^onAccept)(EnpuRtcGroupCallVC *vc);
@property (nonatomic, copy, nullable) void (^onLeft)(NSString *roomId);

- (instancetype)initWithRoomId:(NSString *)roomId
                     channelId:(NSString *)channelId
                     groupName:(NSString *)groupName
                    callerName:(NSString *)callerName
                       isVideo:(BOOL)isVideo
                    isIncoming:(BOOL)isIncoming
              participantCount:(NSInteger)participantCount;
- (void)enterWebRtcRoomWithUrl:(NSString *)urlStr;
- (void)dismissIfRingingForRoomId:(NSString *)targetRoomId;

@end

@implementation EnpuRtcGroupCallVC

- (instancetype)initWithRoomId:(NSString *)roomId
                     channelId:(NSString *)channelId
                     groupName:(NSString *)groupName
                    callerName:(NSString *)callerName
                       isVideo:(BOOL)isVideo
                    isIncoming:(BOOL)isIncoming
              participantCount:(NSInteger)participantCount {
    self = [super init];
    if (self) {
        _roomId = [roomId copy];
        _channelId = [channelId copy];
        _groupName = [groupName copy];
        _callerName = [callerName copy];
        _isVideo = isVideo;
        _isIncoming = isIncoming;
        _participantCount = MAX(1, participantCount);
    }
    return self;
}

- (UIStatusBarStyle)preferredStatusBarStyle {
    return UIStatusBarStyleLightContent;
}

- (void)dealloc {
    if (_webView) {
        [_webView.configuration.userContentController removeScriptMessageHandlerForName:kEnpuRtcGroupScriptHandlerName];
        _webView.UIDelegate = nil;
        _webView.navigationDelegate = nil;
    }
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = enpuRtcColorHex(0x0D1520, 1.0);
    [UIApplication sharedApplication].idleTimerDisabled = YES;

    if (self.isIncoming) {
        [self buildRingingOverlay];
    }
}

- (void)buildRingingOverlay {
    UIView *layer = [[UIView alloc] initWithFrame:self.view.bounds];
    layer.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleHeight;
    layer.backgroundColor = enpuRtcColorHex(0x111D2E, 1.0);
    [self.view addSubview:layer];
    self.ringingLayer = layer;

    UILabel *badge = [[UILabel alloc] init];
    badge.text = self.isVideo ? @"恩普群视频通话邀请" : @"恩普群语音通话邀请";
    badge.textColor = enpuRtcColorHex(0x93C5FD, 1.0);
    badge.font = [UIFont systemFontOfSize:13.0 weight:UIFontWeightMedium];
    badge.textAlignment = NSTextAlignmentCenter;
    badge.backgroundColor = enpuRtcColorHex(0x223855, 1.0);
    badge.layer.cornerRadius = 15.0;
    badge.layer.masksToBounds = YES;
    badge.tag = 2201;
    [layer addSubview:badge];

    UILabel *avatar = [[UILabel alloc] init];
    avatar.text = self.groupName.length > 0 ? [self.groupName substringToIndex:1] : @"群";
    avatar.textColor = [UIColor whiteColor];
    avatar.font = [UIFont systemFontOfSize:36.0 weight:UIFontWeightBold];
    avatar.textAlignment = NSTextAlignmentCenter;
    avatar.backgroundColor = enpuRtcColorHex(0x4A90E2, 1.0);
    avatar.layer.cornerRadius = 48.0;
    avatar.layer.masksToBounds = YES;
    avatar.tag = 2202;
    [layer addSubview:avatar];

    UILabel *titleLbl = [[UILabel alloc] init];
    titleLbl.text = self.groupName ?: @"群聊通话";
    titleLbl.textColor = [UIColor whiteColor];
    titleLbl.font = [UIFont systemFontOfSize:22.0 weight:UIFontWeightSemibold];
    titleLbl.textAlignment = NSTextAlignmentCenter;
    titleLbl.tag = 2203;
    [layer addSubview:titleLbl];

    UILabel *subLbl = [[UILabel alloc] init];
    subLbl.text = [NSString stringWithFormat:@"%@ 邀请您加入群%@通话（当前 %ld 人）",
                   self.callerName.length > 0 ? self.callerName : @"同事",
                   self.isVideo ? @"视频" : @"语音",
                   (long)self.participantCount];
    subLbl.textColor = enpuRtcColorHex(0xCBD5E1, 1.0);
    subLbl.font = [UIFont systemFontOfSize:14.0];
    subLbl.textAlignment = NSTextAlignmentCenter;
    subLbl.numberOfLines = 2;
    subLbl.tag = 2204;
    [layer addSubview:subLbl];

    UIButton *rejectBtn = [UIButton buttonWithType:UIButtonTypeSystem];
    [rejectBtn setTitle:@"拒绝" forState:UIControlStateNormal];
    [rejectBtn setTitleColor:[UIColor whiteColor] forState:UIControlStateNormal];
    rejectBtn.titleLabel.font = [UIFont systemFontOfSize:16.0 weight:UIFontWeightSemibold];
    rejectBtn.backgroundColor = enpuRtcColorHex(0xEF4444, 1.0);
    rejectBtn.layer.cornerRadius = 34.0;
    rejectBtn.tag = 2205;
    [rejectBtn addTarget:self action:@selector(handleRejectTap) forControlEvents:UIControlEventTouchUpInside];
    [layer addSubview:rejectBtn];

    UIButton *acceptBtn = [UIButton buttonWithType:UIButtonTypeSystem];
    [acceptBtn setTitle:@"接听" forState:UIControlStateNormal];
    [acceptBtn setTitleColor:[UIColor whiteColor] forState:UIControlStateNormal];
    acceptBtn.titleLabel.font = [UIFont systemFontOfSize:16.0 weight:UIFontWeightSemibold];
    acceptBtn.backgroundColor = enpuRtcColorHex(0x22C55E, 1.0);
    acceptBtn.layer.cornerRadius = 34.0;
    acceptBtn.tag = 2206;
    [acceptBtn addTarget:self action:@selector(handleAcceptTap) forControlEvents:UIControlEventTouchUpInside];
    [layer addSubview:acceptBtn];
}

- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    CGFloat w = self.view.bounds.size.width;
    CGFloat h = self.view.bounds.size.height;
    UIEdgeInsets safe = self.view.safeAreaInsets;

    if (self.ringingLayer) {
        self.ringingLayer.frame = self.view.bounds;
        [self.ringingLayer viewWithTag:2201].frame = CGRectMake((w - 170.0) * 0.5, safe.top + 38.0, 170.0, 30.0);
        [self.ringingLayer viewWithTag:2202].frame = CGRectMake((w - 96.0) * 0.5, safe.top + 116.0, 96.0, 96.0);
        [self.ringingLayer viewWithTag:2203].frame = CGRectMake(24.0, safe.top + 232.0, w - 48.0, 30.0);
        [self.ringingLayer viewWithTag:2204].frame = CGRectMake(24.0, safe.top + 270.0, w - 48.0, 44.0);
        CGFloat btnY = h - safe.bottom - 124.0;
        [self.ringingLayer viewWithTag:2205].frame = CGRectMake(w * 0.5 - 108.0, btnY, 68.0, 68.0);
        [self.ringingLayer viewWithTag:2206].frame = CGRectMake(w * 0.5 + 40.0, btnY, 68.0, 68.0);
    }
    if (self.webView) {
        self.webView.frame = self.view.bounds;
    }
}

- (void)handleRejectTap {
    void (^cb)(NSString *) = self.onReject;
    NSString *rid = self.roomId;
    [UIApplication sharedApplication].idleTimerDisabled = NO;
    [self dismissViewControllerAnimated:YES completion:^{
        if (cb) cb(rid);
    }];
}

- (void)handleAcceptTap {
    if (self.onAccept) {
        self.onAccept(self);
    }
}

- (void)dismissIfRingingForRoomId:(NSString *)targetRoomId {
    if (self.inRoomMode) return;
    if (targetRoomId.length > 0 && ![targetRoomId isEqualToString:self.roomId]) return;
    [UIApplication sharedApplication].idleTimerDisabled = NO;
    if (self.presentingViewController) {
        [self dismissViewControllerAnimated:YES completion:nil];
    }
}

- (void)enterWebRtcRoomWithUrl:(NSString *)urlStr {
    if (self.inRoomMode) return;
    self.inRoomMode = YES;
    [self.ringingLayer removeFromSuperview];
    self.ringingLayer = nil;

    AVAudioSession *session = [AVAudioSession sharedInstance];
    [session setCategory:AVAudioSessionCategoryPlayAndRecord
             withOptions:(AVAudioSessionCategoryOptionAllowBluetooth |
                          AVAudioSessionCategoryOptionAllowBluetoothA2DP |
                          AVAudioSessionCategoryOptionDefaultToSpeaker)
                   error:nil];
    [session setMode:AVAudioSessionModeVideoChat error:nil];
    [session setActive:YES error:nil];

    WKWebViewConfiguration *cfg = [[WKWebViewConfiguration alloc] init];
    cfg.allowsInlineMediaPlayback = YES;
    cfg.mediaTypesRequiringUserActionForPlayback = WKAudiovisualMediaTypeNone;
    WKUserContentController *ucc = [[WKUserContentController alloc] init];
    [ucc addScriptMessageHandler:[[EnpuRtcGroupWeakScriptProxy alloc] initWithTarget:self]
                            name:kEnpuRtcGroupScriptHandlerName];
    cfg.userContentController = ucc;

    WKWebView *wv = [[WKWebView alloc] initWithFrame:self.view.bounds configuration:cfg];
    wv.UIDelegate = self;
    wv.navigationDelegate = self;
    wv.backgroundColor = enpuRtcColorHex(0x0D1520, 1.0);
    wv.opaque = NO;
    self.webView = wv;
    [self.view addSubview:wv];

    NSURL *url = [NSURL URLWithString:urlStr];
    if (url) {
        [wv loadRequest:[NSURLRequest requestWithURL:url]];
    }
}

#if defined(__IPHONE_15_0) && __IPHONE_OS_VERSION_MAX_ALLOWED >= 150000
- (void)webView:(WKWebView *)webView
requestMediaCapturePermissionForOrigin:(WKSecurityOrigin *)origin
initiatedByFrame:(WKFrameInfo *)frame
           type:(WKMediaCaptureType)type
decisionHandler:(void (^)(WKPermissionDecision decision))decisionHandler API_AVAILABLE(ios(15.0)) {
    decisionHandler(WKPermissionDecisionGrant);
}
#endif

- (void)userContentController:(WKUserContentController *)userContentController
      didReceiveScriptMessage:(WKScriptMessage *)message {
    if (![message.name isEqualToString:kEnpuRtcGroupScriptHandlerName]) return;
    NSDictionary *body = [message.body isKindOfClass:[NSDictionary class]] ? (NSDictionary *)message.body : nil;
    if (!body) return;
    NSString *type = [body[@"type"] isKindOfClass:[NSString class]] ? body[@"type"] : @"";
    if ([type isEqualToString:@"ENPU_RTC_SPEAKER"]) {
        BOOL on = [body[@"on"] boolValue];
        AVAudioSessionPortOverride port = on ? AVAudioSessionPortOverrideSpeaker : AVAudioSessionPortOverrideNone;
        [[AVAudioSession sharedInstance] overrideOutputAudioPort:port error:nil];
    } else if ([type isEqualToString:@"ENPU_RTC_LEFT"]) {
        [self cleanupAndDismiss];
    }
}

- (void)webView:(WKWebView *)webView
didReceiveAuthenticationChallenge:(NSURLAuthenticationChallenge *)challenge
completionHandler:(void (^)(NSURLSessionAuthChallengeDisposition, NSURLCredential * _Nullable))completionHandler {
    NSURLCredential *cred = nil;
    if (enpuRtcEvaluateChallenge(challenge, &cred)) {
        completionHandler(NSURLSessionAuthChallengeUseCredential, cred);
        return;
    }
    completionHandler(NSURLSessionAuthChallengePerformDefaultHandling, nil);
}

- (void)cleanupAndDismiss {
    [UIApplication sharedApplication].idleTimerDisabled = NO;
    [[AVAudioSession sharedInstance] setActive:NO withOptions:AVAudioSessionSetActiveOptionNotifyOthersOnDeactivation error:nil];
    void (^cb)(NSString *) = self.onLeft;
    NSString *rid = self.roomId;
    if (self.presentingViewController) {
        [self dismissViewControllerAnimated:YES completion:^{
            if (cb) cb(rid);
        }];
    } else if (cb) {
        cb(rid);
    }
}

@end

#pragma mark - EnpuRtcManager 实现

@interface EnpuRtcManager () <NSURLSessionWebSocketDelegate,
                              NSURLSessionTaskDelegate,
                              WKAppDelegate,
                              RTC_OBJC_TYPE(RTCPeerConnectionDelegate),
                              EnpuCallViewControllerDelegate>

@property (nonatomic, assign) BOOL started;
@property (nonatomic, assign, readwrite) EnpuRtcCallState callState;

// WebSocket 信令
@property (nonatomic, strong, nullable) NSURLSession *urlSession;
@property (nonatomic, strong, nullable) NSURLSessionWebSocketTask *webSocketTask;
@property (nonatomic, assign) BOOL wsOpen;
@property (nonatomic, copy) NSString *wsUid;
@property (nonatomic, copy) NSString *wsToken;
@property (nonatomic, assign) NSTimeInterval reconnectDelay;
@property (nonatomic, strong, nullable) NSTimer *watchTimer;
@property (nonatomic, strong, nullable) NSTimer *pingTimer;
@property (nonatomic, assign) NSInteger reconnectGeneration;

// 当前通话状态
@property (nonatomic, copy) NSString *currentCallId;
@property (nonatomic, copy) NSString *peerUid;
@property (nonatomic, copy) NSString *peerName;
@property (nonatomic, copy) NSString *peerAvatar;
@property (nonatomic, assign) BOOL isVideoCall;
@property (nonatomic, assign) BOOL isCaller;
@property (nonatomic, assign) BOOL isMuted;
@property (nonatomic, assign) BOOL isSpeakerOn;
@property (nonatomic, assign) BOOL usingFrontCamera;
@property (nonatomic, assign) NSInteger elapsedSec;
@property (nonatomic, copy, nullable) NSString *errorText;
@property (nonatomic, copy) NSString *summarySentForCall;

// 计时器与界面
@property (nonatomic, strong, nullable) NSTimer *durationTimer;
@property (nonatomic, strong, nullable) NSTimer *ringtoneTimer;
@property (nonatomic, strong, nullable) EnpuCallViewController *callVC;

// 多人群通话状态与界面
@property (nonatomic, copy) NSString *activeGroupRoomId;
@property (nonatomic, copy) NSString *activeGroupChannelId;
@property (nonatomic, strong, nullable) EnpuRtcGroupCallVC *groupCallVC;
@property (nonatomic, strong) NSMutableDictionary<NSString *, NSDictionary *> *activeGroupRoomsByChannel;
@property (nonatomic, strong, nullable) UIButton *groupBannerButton;
@property (nonatomic, copy) NSString *groupBannerChannelId;

// WebRTC 核心对象
@property (nonatomic, strong, nullable) RTC_OBJC_TYPE(RTCPeerConnectionFactory) *peerFactory;
@property (nonatomic, strong, nullable) RTC_OBJC_TYPE(RTCPeerConnection) *peerConnection;
@property (nonatomic, strong, nullable) RTC_OBJC_TYPE(RTCAudioTrack) *localAudioTrack;
@property (nonatomic, strong, nullable) RTC_OBJC_TYPE(RTCVideoSource) *localVideoSource;
@property (nonatomic, strong, nullable) RTC_OBJC_TYPE(RTCVideoTrack) *localVideoTrack;
@property (nonatomic, strong, nullable) RTC_OBJC_TYPE(RTCVideoTrack) *remoteVideoTrack;
@property (nonatomic, strong, nullable) RTC_OBJC_TYPE(RTCCameraVideoCapturer) *videoCapturer;
@property (nonatomic, strong) NSMutableArray<RTC_OBJC_TYPE(RTCIceCandidate) *> *pendingCandidates;
@property (nonatomic, assign) BOOL hasRemoteDescription;
@property (nonatomic, assign) BOOL settingUpPeerConnection;
@property (nonatomic, copy, nullable) NSDictionary *pendingRemoteOffer;

@end

@implementation EnpuRtcManager

+ (instancetype)shared {
    static EnpuRtcManager *instance = nil;
    static dispatch_once_t onceToken;
    dispatch_once(&onceToken, ^{
        instance = [[EnpuRtcManager alloc] init];
    });
    return instance;
}

- (instancetype)init {
    self = [super init];
    if (self) {
        _callState = EnpuRtcCallStateIdle;
        _wsUid = @"";
        _wsToken = @"";
        _currentCallId = @"";
        _peerUid = @"";
        _peerName = @"";
        _peerAvatar = @"";
        _summarySentForCall = @"";
        _reconnectDelay = 2.0;
        _usingFrontCamera = YES;
        _pendingCandidates = [NSMutableArray array];
        _activeGroupRoomId = @"";
        _activeGroupChannelId = @"";
        _activeGroupRoomsByChannel = [NSMutableDictionary dictionary];
        _groupBannerChannelId = @"";
    }
    return self;
}

- (BOOL)isInGroupRoom {
    return self.activeGroupRoomId.length > 0 || self.groupCallVC != nil;
}

- (void)start {
    if (self.started) {
        return;
    }
    self.started = YES;

    NSURLSessionConfiguration *sessionCfg = [NSURLSessionConfiguration defaultSessionConfiguration];
    sessionCfg.timeoutIntervalForRequest = 15.0;
    self.urlSession = [NSURLSession sessionWithConfiguration:sessionCfg delegate:self delegateQueue:[NSOperationQueue mainQueue]];

    [self registerConversationEntries];
    [[WKApp shared] addDelegate:self];

    [[NSNotificationCenter defaultCenter] addObserver:self
                                             selector:@selector(handleAppWillEnterForeground)
                                                 name:UIApplicationWillEnterForegroundNotification
                                               object:nil];

    [self ensureConnected];
    self.watchTimer = [NSTimer scheduledTimerWithTimeInterval:3.0
                                                       target:self
                                                     selector:@selector(handleWatchTick)
                                                     userInfo:nil
                                                      repeats:YES];
}

- (void)handleWatchTick {
    [self ensureConnected];
    [self syncTopGroupConversationBanner];
}

#pragma mark - 注册单聊「语音通话」「视频通话」入口

- (void)registerConversationEntries {
    __weak typeof(self) weakSelf = self;

    // 1. 注册到单聊与群聊「+」更多面板（WKPOINT_CATEGORY_PANELMORE_ITEMS）
    [[WKApp shared] setMethod:@"panelmore.enpu.voicecall" handler:^id _Nullable(id _Nonnull param) {
        id<WKConversationContext> ctx = [param isKindOfClass:[NSDictionary class]] ? param[@"context"] : nil;
        if (!ctx || (ctx.channel.channelType != WK_PERSON && ctx.channel.channelType != WK_GROUP)) {
            return nil;
        }
        BOOL isGroup = (ctx.channel.channelType == WK_GROUP);
        UIImage *icon = enpuRtcRenderPanelIcon(@"phone.fill", 48.0, 12.0, 22.0);
        return [WKMoreItemModel initWithImage:icon title:(isGroup ? @"群语音" : @"语音通话") onClick:^(id<WKConversationContext> _Nonnull conversationContext) {
            [weakSelf startCallWithContext:conversationContext isVideo:NO];
        }];
    } category:WKPOINT_CATEGORY_PANELMORE_ITEMS sort:8900];

    [[WKApp shared] setMethod:@"panelmore.enpu.videocall" handler:^id _Nullable(id _Nonnull param) {
        id<WKConversationContext> ctx = [param isKindOfClass:[NSDictionary class]] ? param[@"context"] : nil;
        if (!ctx || (ctx.channel.channelType != WK_PERSON && ctx.channel.channelType != WK_GROUP)) {
            return nil;
        }
        BOOL isGroup = (ctx.channel.channelType == WK_GROUP);
        UIImage *icon = enpuRtcRenderPanelIcon(@"video.fill", 48.0, 12.0, 22.0);
        return [WKMoreItemModel initWithImage:icon title:(isGroup ? @"群视频" : @"视频通话") onClick:^(id<WKConversationContext> _Nonnull conversationContext) {
            [weakSelf startCallWithContext:conversationContext isVideo:YES];
        }];
    } category:WKPOINT_CATEGORY_PANELMORE_ITEMS sort:8890];

    // 2. 同步注册到 TangSengDaoDaoiOS 输入栏功能组（WKPOINT_CATEGORY_PANELFUNCITEM），单聊与群聊均可见
    [[WKApp shared] setMethod:@"panelfunc.enpu.voicecall" handler:^id _Nullable(id _Nonnull param) {
        id<WKConversationContext> ctx = [param isKindOfClass:[NSDictionary class]] ? param[@"context"] : nil;
        if (!ctx || (ctx.channel.channelType != WK_PERSON && ctx.channel.channelType != WK_GROUP)) {
            return nil;
        }
        return [[EnpuRtcFuncItem alloc] initWithVideo:NO sort:5100];
    } category:WKPOINT_CATEGORY_PANELFUNCITEM sort:5100];

    [[WKApp shared] setMethod:@"panelfunc.enpu.videocall" handler:^id _Nullable(id _Nonnull param) {
        id<WKConversationContext> ctx = [param isKindOfClass:[NSDictionary class]] ? param[@"context"] : nil;
        if (!ctx || (ctx.channel.channelType != WK_PERSON && ctx.channel.channelType != WK_GROUP)) {
            return nil;
        }
        return [[EnpuRtcFuncItem alloc] initWithVideo:YES sort:5200];
    } category:WKPOINT_CATEGORY_PANELFUNCITEM sort:5200];
}

#pragma mark - WKAppDelegate & 生命周期

- (void)appLoginSuccess {
    dispatch_async(dispatch_get_main_queue(), ^{
        [self ensureConnected];
    });
}

- (void)appLogout {
    dispatch_async(dispatch_get_main_queue(), ^{
        if (self.callState != EnpuRtcCallStateIdle) {
            [self cleanupCallWithToast:nil];
        }
        [self closeSocket];
    });
}

- (void)handleAppWillEnterForeground {
    dispatch_async(dispatch_get_main_queue(), ^{
        [self ensureConnected];
    });
}

#pragma mark - 动态推导信令与 ICE 地址

- (NSString *)apiOrigin {
    NSString *raw = [WKApp shared].config.apiBaseUrl ?: @"";
    raw = [raw stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
    while ([raw hasSuffix:@"/"]) {
        raw = [raw substringToIndex:raw.length - 1];
    }
    if (raw.length >= 3 && [[raw substringFromIndex:raw.length - 3].lowercaseString isEqualToString:@"/v1"]) {
        raw = [raw substringToIndex:raw.length - 3];
    }
    while ([raw hasSuffix:@"/"]) {
        raw = [raw substringToIndex:raw.length - 1];
    }
    return raw;
}

- (NSString *)wsOrigin {
    NSString *origin = [self apiOrigin];
    NSString *lower = origin.lowercaseString;
    if ([lower hasPrefix:@"https://"]) {
        return [@"wss://" stringByAppendingString:[origin substringFromIndex:8]];
    }
    if ([lower hasPrefix:@"http://"]) {
        return [@"ws://" stringByAppendingString:[origin substringFromIndex:7]];
    }
    return origin;
}

#pragma mark - WebSocket 信令连接与心跳重连

- (void)ensureConnected {
    NSString *uid = [WKApp shared].loginInfo.uid ?: @"";
    NSString *token = [WKApp shared].loginInfo.token ?: @"";
    if (uid.length == 0 || token.length == 0) {
        if (self.webSocketTask) {
            [self closeSocket];
        }
        if (self.callState != EnpuRtcCallStateIdle) {
            [self cleanupCallWithToast:nil];
        }
        return;
    }

    if (self.webSocketTask &&
        self.webSocketTask.state == NSURLSessionTaskStateRunning &&
        [self.wsUid isEqualToString:uid] &&
        [self.wsToken isEqualToString:token]) {
        return;
    }

    [self connectSocketWithUid:uid token:token];
}

- (void)closeSocket {
    self.reconnectGeneration += 1;
    [self.pingTimer invalidate];
    self.pingTimer = nil;
    self.wsOpen = NO;
    if (self.webSocketTask) {
        NSURLSessionWebSocketTask *oldTask = self.webSocketTask;
        self.webSocketTask = nil;
        [oldTask cancelWithCloseCode:NSURLSessionWebSocketCloseCodeNormalClosure reason:nil];
    }
    self.wsUid = @"";
    self.wsToken = @"";
}

- (void)connectSocketWithUid:(NSString *)uid token:(NSString *)token {
    [self closeSocket];

    NSString *wsOrigin = [self wsOrigin];
    if (wsOrigin.length == 0) {
        return;
    }
    NSString *urlStr = [NSString stringWithFormat:@"%@/v1/rtc/ws?uid=%@&token=%@&device=ios",
                        wsOrigin,
                        enpuRtcQueryEncode(uid),
                        enpuRtcQueryEncode(token)];
    NSURL *url = [NSURL URLWithString:urlStr];
    if (!url) {
        return;
    }

    self.wsUid = uid;
    self.wsToken = token;

    NSMutableURLRequest *req = [NSMutableURLRequest requestWithURL:url];
    [req setValue:token forHTTPHeaderField:@"token"];
    NSURLSessionWebSocketTask *task = [self.urlSession webSocketTaskWithRequest:req];
    self.webSocketTask = task;
    [task resume];
    [self receiveNextMessageForTask:task];
}

- (void)scheduleReconnect {
    NSString *uid = [WKApp shared].loginInfo.uid ?: @"";
    NSString *token = [WKApp shared].loginInfo.token ?: @"";
    if (uid.length == 0 || token.length == 0) {
        return;
    }
    NSTimeInterval delay = self.reconnectDelay;
    self.reconnectDelay = MIN(self.reconnectDelay * 1.6, 15.0);
    NSInteger gen = ++self.reconnectGeneration;
    __weak typeof(self) weakSelf = self;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(delay * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
        __strong typeof(weakSelf) strongSelf = weakSelf;
        if (!strongSelf || strongSelf.reconnectGeneration != gen) {
            return;
        }
        [strongSelf ensureConnected];
    });
}

- (void)receiveNextMessageForTask:(NSURLSessionWebSocketTask *)task {
    __weak typeof(self) weakSelf = self;
    [task receiveMessageWithCompletionHandler:^(NSURLSessionWebSocketMessage * _Nullable message, NSError * _Nullable error) {
        dispatch_async(dispatch_get_main_queue(), ^{
            __strong typeof(weakSelf) strongSelf = weakSelf;
            if (!strongSelf || strongSelf.webSocketTask != task) {
                return;
            }
            if (error) {
                strongSelf.wsOpen = NO;
                [strongSelf.pingTimer invalidate];
                strongSelf.pingTimer = nil;
                strongSelf.webSocketTask = nil;
                [strongSelf scheduleReconnect];
                return;
            }
            NSData *rawData = nil;
            if (message.type == NSURLSessionWebSocketMessageTypeString && message.string) {
                rawData = [message.string dataUsingEncoding:NSUTF8StringEncoding];
            } else if (message.type == NSURLSessionWebSocketMessageTypeData) {
                rawData = message.data;
            }
            if (rawData) {
                id obj = [NSJSONSerialization JSONObjectWithData:rawData options:0 error:nil];
                if ([obj isKindOfClass:[NSDictionary class]]) {
                    [strongSelf handleSignalMessage:(NSDictionary *)obj];
                }
            }
            [strongSelf receiveNextMessageForTask:task];
        });
    }];
}

- (void)sendHeartbeatPing {
    if (!self.wsOpen) {
        return;
    }
    [self sendSignal:@{@"type": @"ping"}];
}

- (BOOL)sendSignal:(NSDictionary *)payload {
    if (!self.webSocketTask || !self.wsOpen) {
        return NO;
    }
    NSError *jsonErr = nil;
    NSData *data = [NSJSONSerialization dataWithJSONObject:payload options:0 error:&jsonErr];
    if (jsonErr || !data) {
        return NO;
    }
    NSString *jsonStr = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
    if (!jsonStr) {
        return NO;
    }
    NSURLSessionWebSocketMessage *msg = [[NSURLSessionWebSocketMessage alloc] initWithString:jsonStr];
    [self.webSocketTask sendMessage:msg completionHandler:^(NSError * _Nullable error) {
        // 发送错误由 receiveMessage / didCompleteWithError 统一触发重连
    }];
    return YES;
}

#pragma mark - NSURLSessionWebSocketDelegate

- (void)URLSession:(NSURLSession *)session
didReceiveChallenge:(NSURLAuthenticationChallenge *)challenge
 completionHandler:(void (^)(NSURLSessionAuthChallengeDisposition, NSURLCredential * _Nullable))completionHandler {
    NSURLCredential *cred = nil;
    if (enpuRtcEvaluateChallenge(challenge, &cred)) {
        completionHandler(NSURLSessionAuthChallengeUseCredential, cred);
        return;
    }
    completionHandler(NSURLSessionAuthChallengePerformDefaultHandling, nil);
}

- (void)URLSession:(NSURLSession *)session
     webSocketTask:(NSURLSessionWebSocketTask *)webSocketTask
didOpenWithProtocol:(nullable NSString *)protocol {
    if (webSocketTask != self.webSocketTask) {
        return;
    }
    self.wsOpen = YES;
    self.reconnectDelay = 2.0;
    [self.pingTimer invalidate];
    self.pingTimer = [NSTimer scheduledTimerWithTimeInterval:25.0
                                                      target:self
                                                    selector:@selector(sendHeartbeatPing)
                                                    userInfo:nil
                                                     repeats:YES];
}

- (void)URLSession:(NSURLSession *)session
     webSocketTask:(NSURLSessionWebSocketTask *)webSocketTask
  didCloseWithCode:(NSURLSessionWebSocketCloseCode)closeCode
            reason:(nullable NSData *)reason {
    if (webSocketTask != self.webSocketTask) {
        return;
    }
    self.wsOpen = NO;
    [self.pingTimer invalidate];
    self.pingTimer = nil;
    self.webSocketTask = nil;
    [self scheduleReconnect];
}

- (void)URLSession:(NSURLSession *)session
              task:(NSURLSessionTask *)task
didCompleteWithError:(nullable NSError *)error {
    if (task != self.webSocketTask) {
        return;
    }
    self.wsOpen = NO;
    [self.pingTimer invalidate];
    self.pingTimer = nil;
    self.webSocketTask = nil;
    [self scheduleReconnect];
}

#pragma mark - 权限请求与用户信息解析

- (void)requestMediaPermissionsForVideo:(BOOL)isVideo completion:(void (^)(BOOL audioGranted, BOOL videoGranted))completion {
    void (^checkVideo)(BOOL) = ^(BOOL audioOK) {
        if (!audioOK || !isVideo) {
            dispatch_async(dispatch_get_main_queue(), ^{
                completion(audioOK, NO);
            });
            return;
        }
        AVAuthorizationStatus vStatus = [AVCaptureDevice authorizationStatusForMediaType:AVMediaTypeVideo];
        if (vStatus == AVAuthorizationStatusAuthorized) {
            dispatch_async(dispatch_get_main_queue(), ^{
                completion(YES, YES);
            });
        } else if (vStatus == AVAuthorizationStatusNotDetermined) {
            [AVCaptureDevice requestAccessForMediaType:AVMediaTypeVideo completionHandler:^(BOOL granted) {
                dispatch_async(dispatch_get_main_queue(), ^{
                    completion(YES, granted);
                });
            }];
        } else {
            dispatch_async(dispatch_get_main_queue(), ^{
                completion(YES, NO);
            });
        }
    };

    AVAuthorizationStatus aStatus = [AVCaptureDevice authorizationStatusForMediaType:AVMediaTypeAudio];
    if (aStatus == AVAuthorizationStatusAuthorized) {
        checkVideo(YES);
    } else if (aStatus == AVAuthorizationStatusNotDetermined) {
        [AVCaptureDevice requestAccessForMediaType:AVMediaTypeAudio completionHandler:^(BOOL granted) {
            checkVideo(granted);
        }];
    } else {
        dispatch_async(dispatch_get_main_queue(), ^{
            completion(NO, NO);
        });
    }
}

- (void)resolvePeerUid:(NSString *)uid
          fallbackName:(nullable NSString *)fallbackName
        fallbackAvatar:(nullable NSString *)fallbackAvatar
               outName:(NSString * _Nonnull * _Nonnull)outName
             outAvatar:(NSString * _Nonnull * _Nonnull)outAvatar {
    WKChannel *ch = [WKChannel personWithChannelID:uid];
    WKChannelInfo *info = [[WKSDK shared].channelManager getChannelInfo:ch];
    NSString *name = nil;
    if (info.displayName.length > 0) {
        name = info.displayName;
    } else if (info.name.length > 0) {
        name = info.name;
    } else if (fallbackName.length > 0) {
        name = fallbackName;
    } else {
        name = uid.length > 0 ? uid : @"同事";
    }
    NSString *avatar = @"";
    if (uid.length > 0) {
        avatar = [WKAvatarUtil getAvatar:uid] ?: @"";
    }
    if (avatar.length == 0 && fallbackAvatar.length > 0) {
        avatar = fallbackAvatar;
    }
    *outName = name;
    *outAvatar = avatar;
}

#pragma mark - 发起通话入口

- (void)startCallWithContext:(id<WKConversationContext>)context isVideo:(BOOL)isVideo {
    dispatch_async(dispatch_get_main_queue(), ^{
        [self ensureConnected];
        if (self.callState != EnpuRtcCallStateIdle || self.isInGroupRoom) {
            enpuRtcShowToast(@"当前正在通话中");
            return;
        }
        WKChannel *channel = context.channel;
        if (!channel || channel.channelId.length == 0) {
            return;
        }
        if (channel.channelType == WK_GROUP) {
            if ([context respondsToSelector:@selector(endEditing)]) {
                [context endEditing];
            }
            [self startGroupCallWithChannel:channel isVideo:isVideo];
            return;
        }
        if (channel.channelType != WK_PERSON) {
            enpuRtcShowToast(@"当前会话暂不支持音视频通话");
            return;
        }
        NSString *myUid = [WKApp shared].loginInfo.uid ?: @"";
        if ([channel.channelId isEqualToString:myUid]) {
            enpuRtcShowToast(@"不能给自己拨打电话");
            return;
        }
        if (!self.wsOpen) {
            enpuRtcShowToast(@"通话信令正在重连，请稍后再试");
            [self ensureConnected];
            return;
        }

        if ([context respondsToSelector:@selector(endEditing)]) {
            [context endEditing];
        }

        NSString *targetUid = channel.channelId;
        NSString *resolvedName = targetUid;
        NSString *resolvedAvatar = @"";
        [self resolvePeerUid:targetUid fallbackName:nil fallbackAvatar:nil outName:&resolvedName outAvatar:&resolvedAvatar];

        __weak typeof(self) weakSelf = self;
        [self requestMediaPermissionsForVideo:isVideo completion:^(BOOL audioGranted, BOOL videoGranted) {
            __strong typeof(weakSelf) strongSelf = weakSelf;
            if (!strongSelf) {
                return;
            }
            if (!audioGranted) {
                enpuRtcShowToast(@"请在系统设置中开启麦克风权限后再发起通话");
                return;
            }
            if (isVideo && !videoGranted) {
                enpuRtcShowToast(@"未授权摄像头，将仅开启麦克风参与通话");
            }
            if (strongSelf.callState != EnpuRtcCallStateIdle) {
                return;
            }

            NSString *callId = enpuRtcGenerateCallId();
            strongSelf.currentCallId = callId;
            strongSelf.peerUid = targetUid;
            strongSelf.peerName = resolvedName;
            strongSelf.peerAvatar = resolvedAvatar;
            strongSelf.isVideoCall = isVideo;
            strongSelf.isCaller = YES;
            strongSelf.isMuted = NO;
            strongSelf.isSpeakerOn = isVideo;
            strongSelf.usingFrontCamera = YES;
            strongSelf.elapsedSec = 0;
            strongSelf.errorText = nil;
            strongSelf.summarySentForCall = @"";
            strongSelf.pendingRemoteOffer = nil;
            [strongSelf.pendingCandidates removeAllObjects];
            strongSelf.callState = EnpuRtcCallStateCalling;

            [strongSelf presentCallViewController];
            [strongSelf ensurePeerFactory];
            [strongSelf configureAudioSessionForSpeaker:strongSelf.isSpeakerOn isVideo:isVideo];
            [strongSelf prepareLocalTracksWithVideo:(isVideo && videoGranted)];
            [strongSelf startRingtoneIncoming:NO];
            [strongSelf refreshCallUI];

            NSString *myName = [WKApp shared].loginInfo.extra[@"name"];
            if (![myName isKindOfClass:[NSString class]] || myName.length == 0) {
                myName = myUid.length > 0 ? myUid : @"同事";
            }
            NSString *myAvatar = myUid.length > 0 ? ([WKAvatarUtil getAvatar:myUid] ?: @"") : @"";

            BOOL sent = [strongSelf sendSignal:@{
                @"type": @"call.invite",
                @"callId": callId,
                @"to": targetUid,
                @"callType": isVideo ? @"video" : @"audio",
                @"callerName": myName,
                @"callerAvatar": myAvatar,
            }];
            if (!sent) {
                [strongSelf cleanupCallWithToast:@"呼叫发送失败，请检查网络连接"];
            }
        }];
    });
}

#pragma mark - 通话界面管理

- (void)presentCallViewController {
    [UIApplication sharedApplication].idleTimerDisabled = YES;
    if (!self.callVC) {
        EnpuCallViewController *vc = [[EnpuCallViewController alloc] init];
        vc.delegate = self;
        vc.modalPresentationStyle = UIModalPresentationFullScreen;
        vc.modalTransitionStyle = UIModalTransitionStyleCrossDissolve;
        self.callVC = vc;
    }
    [self refreshCallUI];
    if (!self.callVC.presentingViewController) {
        UIViewController *topVC = enpuRtcTopViewController();
        if (topVC && topVC != self.callVC) {
            [topVC presentViewController:self.callVC animated:YES completion:nil];
        }
    }
}

- (void)refreshCallUI {
    if (!self.callVC) {
        return;
    }
    [self.callVC updateWithState:self.callState
                         isVideo:self.isVideoCall
                        peerName:self.peerName
                      peerAvatar:self.peerAvatar
                      elapsedSec:self.elapsedSec
                           muted:self.isMuted
                       speakerOn:self.isSpeakerOn
                       errorText:self.errorText];
}

#pragma mark - 铃声与计时器

- (void)startRingtoneIncoming:(BOOL)incoming {
    [self stopRingtone];
    NSTimeInterval interval = incoming ? 2.0 : 2.6;
    [self playRingPulseIncoming:incoming];
    self.ringtoneTimer = [NSTimer scheduledTimerWithTimeInterval:interval
                                                          target:self
                                                        selector:@selector(onRingtoneTimerFire:)
                                                        userInfo:@(incoming)
                                                         repeats:YES];
}

- (void)onRingtoneTimerFire:(NSTimer *)timer {
    BOOL incoming = [timer.userInfo boolValue];
    [self playRingPulseIncoming:incoming];
}

- (void)playRingPulseIncoming:(BOOL)incoming {
    if (incoming) {
        AudioServicesPlaySystemSound(1005);
        AudioServicesPlaySystemSound(kSystemSoundID_Vibrate);
    } else {
        AudioServicesPlaySystemSound(1104);
    }
}

- (void)stopRingtone {
    [self.ringtoneTimer invalidate];
    self.ringtoneTimer = nil;
}

- (void)markConnected {
    if (self.callState == EnpuRtcCallStateIdle || self.callState == EnpuRtcCallStateConnected) {
        return;
    }
    [self stopRingtone];
    self.callState = EnpuRtcCallStateConnected;
    self.errorText = nil;
    if (!self.durationTimer) {
        self.durationTimer = [NSTimer scheduledTimerWithTimeInterval:1.0
                                                              target:self
                                                            selector:@selector(onDurationTick)
                                                            userInfo:nil
                                                             repeats:YES];
    }
    [self refreshCallUI];
}

- (void)onDurationTick {
    self.elapsedSec += 1;
    [self refreshCallUI];
}

#pragma mark - 音频路由（扬声器 / 听筒）

- (void)configureAudioSessionForSpeaker:(BOOL)speakerOn isVideo:(BOOL)isVideo {
    RTC_OBJC_TYPE(RTCAudioSession) *rtcSession = [RTC_OBJC_TYPE(RTCAudioSession) sharedInstance];
    [rtcSession lockForConfiguration];
    NSError *err = nil;
    AVAudioSessionCategoryOptions opts = AVAudioSessionCategoryOptionAllowBluetooth | AVAudioSessionCategoryOptionAllowBluetoothA2DP;
    if (speakerOn) {
        opts |= AVAudioSessionCategoryOptionDefaultToSpeaker;
    }
    AVAudioSessionMode mode = isVideo ? AVAudioSessionModeVideoChat : AVAudioSessionModeVoiceChat;
    [rtcSession setCategory:AVAudioSessionCategoryPlayAndRecord mode:mode options:opts error:&err];
    [rtcSession overrideOutputAudioPort:(speakerOn ? AVAudioSessionPortOverrideSpeaker : AVAudioSessionPortOverrideNone) error:&err];
    [rtcSession setActive:YES error:&err];
    [rtcSession unlockForConfiguration];
}

- (void)deactivateAudioSession {
    RTC_OBJC_TYPE(RTCAudioSession) *rtcSession = [RTC_OBJC_TYPE(RTCAudioSession) sharedInstance];
    [rtcSession lockForConfiguration];
    NSError *err = nil;
    [rtcSession overrideOutputAudioPort:AVAudioSessionPortOverrideNone error:&err];
    [rtcSession setActive:NO error:&err];
    [rtcSession unlockForConfiguration];
}

#pragma mark - WebRTC 工厂、媒体采集与 PeerConnection

- (void)ensurePeerFactory {
    if (self.peerFactory) {
        return;
    }
    static dispatch_once_t sslOnce;
    dispatch_once(&sslOnce, ^{
        RTCInitializeSSL();
    });
    RTC_OBJC_TYPE(RTCDefaultVideoEncoderFactory) *encoderFactory = [[RTC_OBJC_TYPE(RTCDefaultVideoEncoderFactory) alloc] init];
    RTC_OBJC_TYPE(RTCDefaultVideoDecoderFactory) *decoderFactory = [[RTC_OBJC_TYPE(RTCDefaultVideoDecoderFactory) alloc] init];
    self.peerFactory = [[RTC_OBJC_TYPE(RTCPeerConnectionFactory) alloc] initWithEncoderFactory:encoderFactory
                                                                                decoderFactory:decoderFactory];
}

- (void)prepareLocalTracksWithVideo:(BOOL)enableVideo {
    [self ensurePeerFactory];
    if (!self.localAudioTrack) {
        RTC_OBJC_TYPE(RTCMediaConstraints) *audioConstraints = [[RTC_OBJC_TYPE(RTCMediaConstraints) alloc] initWithMandatoryConstraints:nil
                                                                                                                    optionalConstraints:nil];
        RTC_OBJC_TYPE(RTCAudioSource) *audioSource = [self.peerFactory audioSourceWithConstraints:audioConstraints];
        self.localAudioTrack = [self.peerFactory audioTrackWithSource:audioSource trackId:@"enpu_audio_0"];
        self.localAudioTrack.isEnabled = !self.isMuted;
    }

    if (enableVideo && !self.localVideoTrack) {
        self.localVideoSource = [self.peerFactory videoSource];
        self.localVideoTrack = [self.peerFactory videoTrackWithSource:self.localVideoSource trackId:@"enpu_video_0"];
        self.localVideoTrack.isEnabled = YES;
        self.videoCapturer = [[RTC_OBJC_TYPE(RTCCameraVideoCapturer) alloc] initWithDelegate:self.localVideoSource];
        if (self.callVC) {
            [self.callVC loadViewIfNeeded];
            [self.localVideoTrack addRenderer:self.callVC.localVideoView];
        }
        [self startCameraCaptureWithFront:self.usingFrontCamera];
    }
}

- (nullable AVCaptureDevice *)cameraDeviceForPosition:(AVCaptureDevicePosition)position {
    NSArray<AVCaptureDevice *> *devices = [RTC_OBJC_TYPE(RTCCameraVideoCapturer) captureDevices];
    for (AVCaptureDevice *device in devices) {
        if (device.position == position) {
            return device;
        }
    }
    return devices.firstObject;
}

- (nullable AVCaptureDeviceFormat *)selectBestFormatForDevice:(AVCaptureDevice *)device targetWidth:(int)targetW targetHeight:(int)targetH {
    NSArray<AVCaptureDeviceFormat *> *formats = [RTC_OBJC_TYPE(RTCCameraVideoCapturer) supportedFormatsForDevice:device];
    AVCaptureDeviceFormat *bestFormat = nil;
    int bestDiff = INT_MAX;
    FourCharCode preferredPixelFormat = self.videoCapturer ? [self.videoCapturer preferredOutputPixelFormat] : kCVPixelFormatType_420YpCbCr8BiPlanarFullRange;
    for (AVCaptureDeviceFormat *fmt in formats) {
        CMVideoDimensions dims = CMVideoFormatDescriptionGetDimensions(fmt.formatDescription);
        FourCharCode pixelFmt = CMFormatDescriptionGetMediaSubType(fmt.formatDescription);
        int diff = abs(targetW - dims.width) + abs(targetH - dims.height);
        if (diff < bestDiff || (diff == bestDiff && pixelFmt == preferredPixelFormat)) {
            bestDiff = diff;
            bestFormat = fmt;
        }
    }
    return bestFormat ?: formats.firstObject;
}

- (NSInteger)selectFpsForFormat:(AVCaptureDeviceFormat *)format {
    Float64 maxFps = 0.0;
    for (AVFrameRateRange *range in format.videoSupportedFrameRateRanges) {
        if (range.maxFrameRate > maxFps) {
            maxFps = range.maxFrameRate;
        }
    }
    NSInteger fps = (NSInteger)llround(maxFps);
    if (fps <= 0) {
        return 24;
    }
    return MIN(MAX(fps, 15), 30);
}

- (void)startCameraCaptureWithFront:(BOOL)front {
    if (!self.videoCapturer) {
        return;
    }
    AVCaptureDevicePosition pos = front ? AVCaptureDevicePositionFront : AVCaptureDevicePositionBack;
    AVCaptureDevice *device = [self cameraDeviceForPosition:pos];
    if (!device) {
        return;
    }
    AVCaptureDeviceFormat *format = [self selectBestFormatForDevice:device targetWidth:1280 targetHeight:720];
    if (!format) {
        return;
    }
    NSInteger fps = [self selectFpsForFormat:format];
    [self.videoCapturer startCaptureWithDevice:device format:format fps:fps completionHandler:nil];
}

- (void)fetchIceServersWithCompletion:(void (^)(NSArray<RTC_OBJC_TYPE(RTCIceServer) *> *iceServers))completion {
    NSString *origin = [self apiOrigin];
    NSString *uid = [WKApp shared].loginInfo.uid ?: @"";
    NSString *token = [WKApp shared].loginInfo.token ?: @"";
    if (origin.length == 0 || token.length == 0) {
        completion(@[]);
        return;
    }
    NSString *urlStr = [NSString stringWithFormat:@"%@/v1/rtc/iceservers?uid=%@", origin, enpuRtcQueryEncode(uid)];
    NSURL *url = [NSURL URLWithString:urlStr];
    if (!url) {
        completion(@[]);
        return;
    }
    NSMutableURLRequest *req = [NSMutableURLRequest requestWithURL:url];
    req.HTTPMethod = @"GET";
    req.timeoutInterval = 8.0;
    [req setValue:token forHTTPHeaderField:@"token"];

    NSURLSessionDataTask *task = [self.urlSession dataTaskWithRequest:req completionHandler:^(NSData * _Nullable data, NSURLResponse * _Nullable response, NSError * _Nullable error) {
        NSMutableArray<RTC_OBJC_TYPE(RTCIceServer) *> *servers = [NSMutableArray array];
        if (!error && data) {
            id obj = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
            if ([obj isKindOfClass:[NSDictionary class]]) {
                NSArray *rawList = obj[@"iceServers"];
                if ([rawList isKindOfClass:[NSArray class]]) {
                    for (id entry in rawList) {
                        if (![entry isKindOfClass:[NSDictionary class]]) {
                            continue;
                        }
                        id urlsObj = entry[@"urls"];
                        NSMutableArray<NSString *> *urlStrings = [NSMutableArray array];
                        if ([urlsObj isKindOfClass:[NSString class]]) {
                            [urlStrings addObject:(NSString *)urlsObj];
                        } else if ([urlsObj isKindOfClass:[NSArray class]]) {
                            for (id u in (NSArray *)urlsObj) {
                                if ([u isKindOfClass:[NSString class]]) {
                                    [urlStrings addObject:(NSString *)u];
                                }
                            }
                        }
                        if (urlStrings.count == 0) {
                            continue;
                        }
                        NSString *username = [entry[@"username"] isKindOfClass:[NSString class]] ? entry[@"username"] : nil;
                        NSString *credential = [entry[@"credential"] isKindOfClass:[NSString class]] ? entry[@"credential"] : nil;
                        RTC_OBJC_TYPE(RTCIceServer) *ice = nil;
                        if (username.length > 0 || credential.length > 0) {
                            ice = [[RTC_OBJC_TYPE(RTCIceServer) alloc] initWithURLStrings:urlStrings username:username credential:credential];
                        } else {
                            ice = [[RTC_OBJC_TYPE(RTCIceServer) alloc] initWithURLStrings:urlStrings];
                        }
                        if (ice) {
                            [servers addObject:ice];
                        }
                    }
                }
            }
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            completion(servers);
        });
    }];
    [task resume];
}

- (void)setupPeerConnectionForCallId:(NSString *)callId completion:(void (^)(BOOL ok))completion {
    [self closePeerConnection];
    self.settingUpPeerConnection = YES;
    self.hasRemoteDescription = NO;

    __weak typeof(self) weakSelf = self;
    [self fetchIceServersWithCompletion:^(NSArray<RTC_OBJC_TYPE(RTCIceServer) *> *iceServers) {
        __strong typeof(weakSelf) strongSelf = weakSelf;
        if (!strongSelf || ![strongSelf.currentCallId isEqualToString:callId] || strongSelf.callState == EnpuRtcCallStateIdle) {
            completion(NO);
            return;
        }
        strongSelf.settingUpPeerConnection = NO;
        [strongSelf ensurePeerFactory];

        RTC_OBJC_TYPE(RTCConfiguration) *config = [[RTC_OBJC_TYPE(RTCConfiguration) alloc] init];
        config.iceServers = iceServers;
        config.sdpSemantics = RTCSdpSemanticsUnifiedPlan;
        config.continualGatheringPolicy = RTCContinualGatheringPolicyGatherContinually;

        RTC_OBJC_TYPE(RTCMediaConstraints) *pcConstraints = [[RTC_OBJC_TYPE(RTCMediaConstraints) alloc] initWithMandatoryConstraints:nil
                                                                                                                 optionalConstraints:@{@"DtlsSrtpKeyAgreement": @"true"}];
        RTC_OBJC_TYPE(RTCPeerConnection) *pc = [strongSelf.peerFactory peerConnectionWithConfiguration:config
                                                                                           constraints:pcConstraints
                                                                                              delegate:strongSelf];
        if (!pc) {
            completion(NO);
            return;
        }
        strongSelf.peerConnection = pc;

        NSArray<NSString *> *streamIds = @[@"enpu_stream"];
        if (strongSelf.localAudioTrack) {
            [pc addTrack:strongSelf.localAudioTrack streamIds:streamIds];
        }
        if (strongSelf.localVideoTrack) {
            [pc addTrack:strongSelf.localVideoTrack streamIds:streamIds];
        }

        completion(YES);
    }];
}

- (RTC_OBJC_TYPE(RTCMediaConstraints) *)sdpConstraints {
    NSDictionary<NSString *, NSString *> *mandatory = @{
        kRTCMediaConstraintsOfferToReceiveAudio: kRTCMediaConstraintsValueTrue,
        kRTCMediaConstraintsOfferToReceiveVideo: self.isVideoCall ? kRTCMediaConstraintsValueTrue : kRTCMediaConstraintsValueFalse,
    };
    return [[RTC_OBJC_TYPE(RTCMediaConstraints) alloc] initWithMandatoryConstraints:mandatory optionalConstraints:nil];
}

- (void)flushPendingCandidates {
    if (!self.peerConnection || !self.hasRemoteDescription || self.pendingCandidates.count == 0) {
        return;
    }
    NSArray<RTC_OBJC_TYPE(RTCIceCandidate) *> *queue = [self.pendingCandidates copy];
    [self.pendingCandidates removeAllObjects];
    for (RTC_OBJC_TYPE(RTCIceCandidate) *cand in queue) {
        [self.peerConnection addIceCandidate:cand completionHandler:^(NSError * _Nullable error) {
            // 忽略单个过期 candidate 失败
        }];
    }
}

- (void)processRemoteOfferDict:(NSDictionary *)sdpDict callId:(NSString *)callId {
    if (!self.peerConnection || ![self.currentCallId isEqualToString:callId]) {
        return;
    }
    NSString *sdpStr = [sdpDict[@"sdp"] isKindOfClass:[NSString class]] ? sdpDict[@"sdp"] : @"";
    NSString *typeStr = [sdpDict[@"type"] isKindOfClass:[NSString class]] ? sdpDict[@"type"] : @"offer";
    if (sdpStr.length == 0) {
        return;
    }
    RTCSdpType sdpType = [RTC_OBJC_TYPE(RTCSessionDescription) typeForString:typeStr];
    RTC_OBJC_TYPE(RTCSessionDescription) *remoteDesc = [[RTC_OBJC_TYPE(RTCSessionDescription) alloc] initWithType:sdpType sdp:sdpStr];

    __weak typeof(self) weakSelf = self;
    [self.peerConnection setRemoteDescription:remoteDesc completionHandler:^(NSError * _Nullable error) {
        dispatch_async(dispatch_get_main_queue(), ^{
            __strong typeof(weakSelf) strongSelf = weakSelf;
            if (!strongSelf || ![strongSelf.currentCallId isEqualToString:callId] || !strongSelf.peerConnection) {
                return;
            }
            if (error) {
                [strongSelf hangupWithReason:@"remote_offer_failed"];
                return;
            }
            strongSelf.hasRemoteDescription = YES;
            [strongSelf flushPendingCandidates];

            [strongSelf.peerConnection answerForConstraints:[strongSelf sdpConstraints] completionHandler:^(RTC_OBJC_TYPE(RTCSessionDescription) * _Nullable answerSdp, NSError * _Nullable ansErr) {
                dispatch_async(dispatch_get_main_queue(), ^{
                    __strong typeof(weakSelf) s2 = weakSelf;
                    if (!s2 || ![s2.currentCallId isEqualToString:callId] || !s2.peerConnection) {
                        return;
                    }
                    if (ansErr || !answerSdp) {
                        [s2 hangupWithReason:@"answer_failed"];
                        return;
                    }
                    [s2.peerConnection setLocalDescription:answerSdp completionHandler:^(NSError * _Nullable setErr) {
                        dispatch_async(dispatch_get_main_queue(), ^{
                            __strong typeof(weakSelf) s3 = weakSelf;
                            if (!s3 || ![s3.currentCallId isEqualToString:callId]) {
                                return;
                            }
                            if (setErr) {
                                [s3 hangupWithReason:@"set_local_answer_failed"];
                                return;
                            }
                            [s3 sendSignal:@{
                                @"type": @"call.answer",
                                @"callId": callId,
                                @"to": s3.peerUid,
                                @"sdp": @{
                                    @"type": [RTC_OBJC_TYPE(RTCSessionDescription) stringForType:answerSdp.type],
                                    @"sdp": answerSdp.sdp ?: @"",
                                },
                            }];
                        });
                    }];
                });
            }];
        });
    }];
}

#pragma mark - 收到信令消息处理

- (void)handleSignalMessage:(NSDictionary *)msg {
    NSString *type = [msg[@"type"] isKindOfClass:[NSString class]] ? msg[@"type"] : @"";
    NSString *callId = [msg[@"callId"] isKindOfClass:[NSString class]] ? msg[@"callId"] : @"";

    if ([type isEqualToString:@"hello"] || [type isEqualToString:@"pong"]) {
        return;
    }

    // 多人群通话房间信令处理
    if ([type isEqualToString:@"room.invite"]) {
        NSString *roomId = [msg[@"roomId"] isKindOfClass:[NSString class]] ? msg[@"roomId"] : @"";
        NSString *channelId = [msg[@"channelId"] isKindOfClass:[NSString class]] ? msg[@"channelId"] : @"";
        if (roomId.length == 0 || self.callState != EnpuRtcCallStateIdle || self.isInGroupRoom) {
            return;
        }
        BOOL isVideo = [msg[@"callType"] isKindOfClass:[NSString class]] && [msg[@"callType"] isEqualToString:@"video"];
        NSString *groupName = [msg[@"groupName"] isKindOfClass:[NSString class]] && [msg[@"groupName"] length] > 0
            ? msg[@"groupName"] : @"群聊通话";
        NSString *fromName = [msg[@"fromName"] isKindOfClass:[NSString class]] && [msg[@"fromName"] length] > 0
            ? msg[@"fromName"] : @"同事";
        NSInteger pCount = [msg[@"participantCount"] respondsToSelector:@selector(integerValue)]
            ? [msg[@"participantCount"] integerValue] : 1;
        if (channelId.length > 0) {
            self.activeGroupRoomsByChannel[channelId] = @{
                @"roomId": roomId,
                @"channelId": channelId,
                @"groupName": groupName,
                @"callType": isVideo ? @"video" : @"audio",
                @"participantCount": @(pCount),
            };
        }
        [self presentGroupIncomingRoomId:roomId
                               channelId:channelId
                               groupName:groupName
                              callerName:fromName
                                 isVideo:isVideo
                        participantCount:pCount];
        return;
    }

    if ([type isEqualToString:@"room.handled"] || [type isEqualToString:@"room.cancel"] || [type isEqualToString:@"room.timeout"]) {
        NSString *roomId = [msg[@"roomId"] isKindOfClass:[NSString class]] ? msg[@"roomId"] : @"";
        if (self.groupCallVC && !self.groupCallVC.inRoomMode) {
            [self stopRingtone];
            [self.groupCallVC dismissIfRingingForRoomId:roomId];
            self.groupCallVC = nil;
        }
        return;
    }

    if ([type isEqualToString:@"room.state"]) {
        NSString *channelId = [msg[@"channelId"] isKindOfClass:[NSString class]] ? msg[@"channelId"] : @"";
        BOOL active = [msg[@"active"] boolValue];
        NSDictionary *roomDict = [msg[@"room"] isKindOfClass:[NSDictionary class]] ? msg[@"room"] : nil;
        if (channelId.length > 0) {
            if (active && roomDict) {
                self.activeGroupRoomsByChannel[channelId] = roomDict;
            } else {
                [self.activeGroupRoomsByChannel removeObjectForKey:channelId];
            }
            [self syncTopGroupConversationBanner];
        }
        return;
    }

    if ([type isEqualToString:@"room.ended"]) {
        NSString *roomId = [msg[@"roomId"] isKindOfClass:[NSString class]] ? msg[@"roomId"] : @"";
        NSString *channelId = [msg[@"channelId"] isKindOfClass:[NSString class]] ? msg[@"channelId"] : @"";
        if (self.groupCallVC && !self.groupCallVC.inRoomMode) {
            [self stopRingtone];
            [self.groupCallVC dismissIfRingingForRoomId:roomId];
            self.groupCallVC = nil;
        }
        if (channelId.length > 0) {
            [self.activeGroupRoomsByChannel removeObjectForKey:channelId];
            [self syncTopGroupConversationBanner];
        }
        return;
    }

    if ([type isEqualToString:@"call.invite"]) {
        NSString *fromUid = [msg[@"from"] isKindOfClass:[NSString class]] ? msg[@"from"] : @"";
        if (self.callState != EnpuRtcCallStateIdle || self.isInGroupRoom) {
            if (callId.length > 0 && fromUid.length > 0) {
                [self sendSignal:@{
                    @"type": @"call.reject",
                    @"callId": callId,
                    @"to": fromUid,
                    @"reason": @"busy",
                }];
            }
            return;
        }
        BOOL isVideo = [msg[@"callType"] isKindOfClass:[NSString class]] && [msg[@"callType"] isEqualToString:@"video"];
        NSString *fromName = [msg[@"fromName"] isKindOfClass:[NSString class]] ? msg[@"fromName"] : nil;
        NSString *fromAvatar = [msg[@"fromAvatar"] isKindOfClass:[NSString class]] ? msg[@"fromAvatar"] : nil;
        NSString *resolvedName = fromUid;
        NSString *resolvedAvatar = @"";
        [self resolvePeerUid:fromUid fallbackName:fromName fallbackAvatar:fromAvatar outName:&resolvedName outAvatar:&resolvedAvatar];

        self.currentCallId = callId;
        self.peerUid = fromUid;
        self.peerName = resolvedName;
        self.peerAvatar = resolvedAvatar;
        self.isVideoCall = isVideo;
        self.isCaller = NO;
        self.isMuted = NO;
        self.isSpeakerOn = isVideo;
        self.usingFrontCamera = YES;
        self.elapsedSec = 0;
        self.errorText = nil;
        self.summarySentForCall = @"";
        self.pendingRemoteOffer = nil;
        [self.pendingCandidates removeAllObjects];
        self.callState = EnpuRtcCallStateIncoming;

        [self presentCallViewController];
        [self startRingtoneIncoming:YES];
        return;
    }

    if (self.currentCallId.length == 0 || (callId.length > 0 && ![callId isEqualToString:self.currentCallId])) {
        return;
    }

    if ([type isEqualToString:@"call.ringing"]) {
        return;
    }

    if ([type isEqualToString:@"call.offline"]) {
        if (self.isCaller) {
            [self sendCallerSummaryForCallId:self.currentCallId peerUid:self.peerUid isVideo:self.isVideoCall detail:@"对方暂不在线"];
        }
        [self cleanupCallWithToast:@"对方当前不在线"];
        return;
    }

    if ([type isEqualToString:@"call.busy"]) {
        if (self.isCaller) {
            [self sendCallerSummaryForCallId:self.currentCallId peerUid:self.peerUid isVideo:self.isVideoCall detail:@"对方忙线中"];
        }
        [self cleanupCallWithToast:@"对方正在通话中"];
        return;
    }

    if ([type isEqualToString:@"call.timeout"]) {
        if (self.isCaller) {
            [self sendCallerSummaryForCallId:self.currentCallId peerUid:self.peerUid isVideo:self.isVideoCall detail:@"无人接听"];
        }
        [self cleanupCallWithToast:@"对方无人接听"];
        return;
    }

    if ([type isEqualToString:@"call.reject"]) {
        if (self.isCaller) {
            [self sendCallerSummaryForCallId:self.currentCallId peerUid:self.peerUid isVideo:self.isVideoCall detail:@"对方已拒绝"];
        }
        [self cleanupCallWithToast:@"对方已拒绝通话"];
        return;
    }

    if ([type isEqualToString:@"call.cancel"]) {
        [self cleanupCallWithToast:@"对方已取消呼叫"];
        return;
    }

    if ([type isEqualToString:@"call.handled"]) {
        [self cleanupCallWithToast:nil];
        return;
    }

    if ([type isEqualToString:@"call.hangup"]) {
        if (self.isCaller) {
            NSString *detail = self.elapsedSec > 0
                ? [NSString stringWithFormat:@"通话时长 %@", enpuRtcFormatDuration(self.elapsedSec)]
                : @"已挂断";
            [self sendCallerSummaryForCallId:self.currentCallId peerUid:self.peerUid isVideo:self.isVideoCall detail:detail];
        }
        [self cleanupCallWithToast:@"通话已结束"];
        return;
    }

    if ([type isEqualToString:@"call.accept"] && self.isCaller) {
        [self stopRingtone];
        self.callState = EnpuRtcCallStateConnecting;
        self.errorText = nil;
        [self refreshCallUI];

        NSString *activeCallId = self.currentCallId;
        __weak typeof(self) weakSelf = self;
        [self setupPeerConnectionForCallId:activeCallId completion:^(BOOL ok) {
            __strong typeof(weakSelf) strongSelf = weakSelf;
            if (!strongSelf || ![strongSelf.currentCallId isEqualToString:activeCallId]) {
                return;
            }
            if (!ok || !strongSelf.peerConnection) {
                [strongSelf hangupWithReason:@"pc_setup_failed"];
                return;
            }
            [strongSelf.peerConnection offerForConstraints:[strongSelf sdpConstraints] completionHandler:^(RTC_OBJC_TYPE(RTCSessionDescription) * _Nullable offerSdp, NSError * _Nullable err) {
                dispatch_async(dispatch_get_main_queue(), ^{
                    __strong typeof(weakSelf) s2 = weakSelf;
                    if (!s2 || ![s2.currentCallId isEqualToString:activeCallId] || !s2.peerConnection) {
                        return;
                    }
                    if (err || !offerSdp) {
                        [s2 hangupWithReason:@"offer_failed"];
                        return;
                    }
                    [s2.peerConnection setLocalDescription:offerSdp completionHandler:^(NSError * _Nullable setErr) {
                        dispatch_async(dispatch_get_main_queue(), ^{
                            __strong typeof(weakSelf) s3 = weakSelf;
                            if (!s3 || ![s3.currentCallId isEqualToString:activeCallId]) {
                                return;
                            }
                            if (setErr) {
                                [s3 hangupWithReason:@"set_local_offer_failed"];
                                return;
                            }
                            [s3 sendSignal:@{
                                @"type": @"call.offer",
                                @"callId": activeCallId,
                                @"to": s3.peerUid,
                                @"sdp": @{
                                    @"type": [RTC_OBJC_TYPE(RTCSessionDescription) stringForType:offerSdp.type],
                                    @"sdp": offerSdp.sdp ?: @"",
                                },
                            }];
                        });
                    }];
                });
            }];
        }];
        return;
    }

    if ([type isEqualToString:@"call.offer"]) {
        NSDictionary *sdpDict = [msg[@"sdp"] isKindOfClass:[NSDictionary class]] ? msg[@"sdp"] : nil;
        if (!sdpDict) {
            return;
        }
        NSString *activeCallId = self.currentCallId;
        if (self.peerConnection) {
            [self processRemoteOfferDict:sdpDict callId:activeCallId];
        } else if (self.settingUpPeerConnection) {
            self.pendingRemoteOffer = sdpDict;
        } else {
            self.pendingRemoteOffer = sdpDict;
            __weak typeof(self) weakSelf = self;
            [self setupPeerConnectionForCallId:activeCallId completion:^(BOOL ok) {
                __strong typeof(weakSelf) strongSelf = weakSelf;
                if (!strongSelf || ![strongSelf.currentCallId isEqualToString:activeCallId]) {
                    return;
                }
                if (!ok) {
                    [strongSelf hangupWithReason:@"offer_pc_failed"];
                    return;
                }
                NSDictionary *queuedOffer = strongSelf.pendingRemoteOffer;
                strongSelf.pendingRemoteOffer = nil;
                if (queuedOffer) {
                    [strongSelf processRemoteOfferDict:queuedOffer callId:activeCallId];
                }
            }];
        }
        return;
    }

    if ([type isEqualToString:@"call.answer"]) {
        NSDictionary *sdpDict = [msg[@"sdp"] isKindOfClass:[NSDictionary class]] ? msg[@"sdp"] : nil;
        if (!sdpDict || !self.peerConnection) {
            return;
        }
        NSString *sdpStr = [sdpDict[@"sdp"] isKindOfClass:[NSString class]] ? sdpDict[@"sdp"] : @"";
        NSString *typeStr = [sdpDict[@"type"] isKindOfClass:[NSString class]] ? sdpDict[@"type"] : @"answer";
        if (sdpStr.length == 0) {
            return;
        }
        NSString *activeCallId = self.currentCallId;
        RTCSdpType sdpType = [RTC_OBJC_TYPE(RTCSessionDescription) typeForString:typeStr];
        RTC_OBJC_TYPE(RTCSessionDescription) *remoteDesc = [[RTC_OBJC_TYPE(RTCSessionDescription) alloc] initWithType:sdpType sdp:sdpStr];
        __weak typeof(self) weakSelf = self;
        [self.peerConnection setRemoteDescription:remoteDesc completionHandler:^(NSError * _Nullable error) {
            dispatch_async(dispatch_get_main_queue(), ^{
                __strong typeof(weakSelf) strongSelf = weakSelf;
                if (!strongSelf || ![strongSelf.currentCallId isEqualToString:activeCallId] || error) {
                    return;
                }
                strongSelf.hasRemoteDescription = YES;
                [strongSelf flushPendingCandidates];
            });
        }];
        return;
    }

    if ([type isEqualToString:@"call.ice"]) {
        NSDictionary *candDict = [msg[@"candidate"] isKindOfClass:[NSDictionary class]] ? msg[@"candidate"] : nil;
        if (!candDict) {
            return;
        }
        NSString *candStr = [candDict[@"candidate"] isKindOfClass:[NSString class]] ? candDict[@"candidate"] : @"";
        if (candStr.length == 0) {
            return;
        }
        NSString *sdpMid = [candDict[@"sdpMid"] isKindOfClass:[NSString class]] ? candDict[@"sdpMid"] : nil;
        int mlineIndex = [candDict[@"sdpMLineIndex"] respondsToSelector:@selector(intValue)] ? [candDict[@"sdpMLineIndex"] intValue] : 0;
        RTC_OBJC_TYPE(RTCIceCandidate) *candidate = [[RTC_OBJC_TYPE(RTCIceCandidate) alloc] initWithSdp:candStr
                                                                                          sdpMLineIndex:mlineIndex
                                                                                                 sdpMid:sdpMid];
        if (self.peerConnection && self.hasRemoteDescription) {
            [self.peerConnection addIceCandidate:candidate completionHandler:^(NSError * _Nullable error) {
                // 忽略单个 candidate 错误
            }];
        } else {
            [self.pendingCandidates addObject:candidate];
        }
    }
}

#pragma mark - EnpuCallViewControllerDelegate 用户交互

- (void)enpuCallVCDidTapAccept {
    if (self.callState != EnpuRtcCallStateIncoming) {
        return;
    }
    [self stopRingtone];
    NSString *activeCallId = self.currentCallId;
    NSString *activePeer = self.peerUid;
    BOOL isVideo = self.isVideoCall;

    __weak typeof(self) weakSelf = self;
    [self requestMediaPermissionsForVideo:isVideo completion:^(BOOL audioGranted, BOOL videoGranted) {
        __strong typeof(weakSelf) strongSelf = weakSelf;
        if (!strongSelf || ![strongSelf.currentCallId isEqualToString:activeCallId] || strongSelf.callState != EnpuRtcCallStateIncoming) {
            return;
        }
        if (!audioGranted) {
            enpuRtcShowToast(@"未授权麦克风，无法接听通话");
            [strongSelf rejectWithReason:@"media_denied"];
            return;
        }
        if (isVideo && !videoGranted) {
            enpuRtcShowToast(@"未授权摄像头，将仅开启麦克风参与通话");
        }

        strongSelf.callState = EnpuRtcCallStateConnecting;
        strongSelf.errorText = nil;
        [strongSelf configureAudioSessionForSpeaker:strongSelf.isSpeakerOn isVideo:isVideo];
        [strongSelf prepareLocalTracksWithVideo:(isVideo && videoGranted)];
        [strongSelf refreshCallUI];

        [strongSelf setupPeerConnectionForCallId:activeCallId completion:^(BOOL ok) {
            __strong typeof(weakSelf) s2 = weakSelf;
            if (!s2 || ![s2.currentCallId isEqualToString:activeCallId]) {
                return;
            }
            if (!ok) {
                [s2 hangupWithReason:@"setup_failed"];
                return;
            }
            [s2 sendSignal:@{
                @"type": @"call.accept",
                @"callId": activeCallId,
                @"to": activePeer,
            }];
            NSDictionary *queuedOffer = s2.pendingRemoteOffer;
            s2.pendingRemoteOffer = nil;
            if (queuedOffer) {
                [s2 processRemoteOfferDict:queuedOffer callId:activeCallId];
            }
        }];
    }];
}

- (void)enpuCallVCDidTapReject {
    [self rejectWithReason:@"rejected"];
}

- (void)rejectWithReason:(NSString *)reason {
    if (self.callState != EnpuRtcCallStateIncoming) {
        return;
    }
    [self stopRingtone];
    [self sendSignal:@{
        @"type": @"call.reject",
        @"callId": self.currentCallId,
        @"to": self.peerUid,
        @"reason": reason ?: @"rejected",
    }];
    [self cleanupCallWithToast:nil];
}

- (void)enpuCallVCDidTapHangup {
    [self hangupWithReason:@"hangup"];
}

- (void)hangupWithReason:(NSString *)reason {
    if (self.callState == EnpuRtcCallStateIdle) {
        return;
    }
    [self stopRingtone];
    EnpuRtcCallState prevState = self.callState;
    NSString *callId = self.currentCallId;
    NSString *peerUid = self.peerUid;
    BOOL isCaller = self.isCaller;
    BOOL isVideo = self.isVideoCall;
    NSInteger elapsed = self.elapsedSec;

    if (prevState == EnpuRtcCallStateCalling && isCaller) {
        [self sendSignal:@{
            @"type": @"call.cancel",
            @"callId": callId,
            @"to": peerUid,
        }];
        [self sendCallerSummaryForCallId:callId peerUid:peerUid isVideo:isVideo detail:@"已取消"];
    } else if (prevState == EnpuRtcCallStateIncoming) {
        [self sendSignal:@{
            @"type": @"call.reject",
            @"callId": callId,
            @"to": peerUid,
            @"reason": reason ?: @"rejected",
        }];
    } else {
        [self sendSignal:@{
            @"type": @"call.hangup",
            @"callId": callId,
            @"to": peerUid,
            @"reason": reason ?: @"hangup",
        }];
        if (isCaller) {
            NSString *detail = elapsed > 0
                ? [NSString stringWithFormat:@"通话时长 %@", enpuRtcFormatDuration(elapsed)]
                : @"已结束";
            [self sendCallerSummaryForCallId:callId peerUid:peerUid isVideo:isVideo detail:detail];
        }
    }
    [self cleanupCallWithToast:nil];
}

- (void)enpuCallVCDidTapToggleMute {
    self.isMuted = !self.isMuted;
    if (self.localAudioTrack) {
        self.localAudioTrack.isEnabled = !self.isMuted;
    }
    [self refreshCallUI];
}

- (void)enpuCallVCDidTapToggleSpeaker {
    self.isSpeakerOn = !self.isSpeakerOn;
    [self configureAudioSessionForSpeaker:self.isSpeakerOn isVideo:self.isVideoCall];
    [self refreshCallUI];
}

- (void)enpuCallVCDidTapSwitchCamera {
    if (!self.videoCapturer || !self.isVideoCall) {
        return;
    }
    self.usingFrontCamera = !self.usingFrontCamera;
    BOOL targetFront = self.usingFrontCamera;
    __weak typeof(self) weakSelf = self;
    [self.videoCapturer stopCaptureWithCompletionHandler:^{
        dispatch_async(dispatch_get_main_queue(), ^{
            __strong typeof(weakSelf) strongSelf = weakSelf;
            if (!strongSelf || strongSelf.callState == EnpuRtcCallStateIdle) {
                return;
            }
            [strongSelf startCameraCaptureWithFront:targetFront];
        });
    }];
}

#pragma mark - RTCPeerConnectionDelegate

- (void)peerConnection:(RTC_OBJC_TYPE(RTCPeerConnection) *)peerConnection
didChangeSignalingState:(RTCSignalingState)stateChanged {
}

- (void)peerConnection:(RTC_OBJC_TYPE(RTCPeerConnection) *)peerConnection
          didAddStream:(RTC_OBJC_TYPE(RTCMediaStream) *)stream {
}

- (void)peerConnection:(RTC_OBJC_TYPE(RTCPeerConnection) *)peerConnection
       didRemoveStream:(RTC_OBJC_TYPE(RTCMediaStream) *)stream {
}

- (void)peerConnectionShouldNegotiate:(RTC_OBJC_TYPE(RTCPeerConnection) *)peerConnection {
}

- (void)peerConnection:(RTC_OBJC_TYPE(RTCPeerConnection) *)peerConnection
didChangeIceConnectionState:(RTCIceConnectionState)newState {
    dispatch_async(dispatch_get_main_queue(), ^{
        if (peerConnection != self.peerConnection || self.callState == EnpuRtcCallStateIdle) {
            return;
        }
        if (newState == RTCIceConnectionStateConnected || newState == RTCIceConnectionStateCompleted) {
            [self markConnected];
        } else if (newState == RTCIceConnectionStateFailed) {
            self.errorText = @"媒体连接失败，请检查网络";
            [self refreshCallUI];
        }
    });
}

- (void)peerConnection:(RTC_OBJC_TYPE(RTCPeerConnection) *)peerConnection
didChangeConnectionState:(RTCPeerConnectionState)newState {
    dispatch_async(dispatch_get_main_queue(), ^{
        if (peerConnection != self.peerConnection || self.callState == EnpuRtcCallStateIdle) {
            return;
        }
        if (newState == RTCPeerConnectionStateConnected) {
            [self markConnected];
        } else if (newState == RTCPeerConnectionStateFailed) {
            self.errorText = @"媒体连接失败，请检查网络";
            [self refreshCallUI];
        }
    });
}

- (void)peerConnection:(RTC_OBJC_TYPE(RTCPeerConnection) *)peerConnection
didChangeIceGatheringState:(RTCIceGatheringState)newState {
}

- (void)peerConnection:(RTC_OBJC_TYPE(RTCPeerConnection) *)peerConnection
didGenerateIceCandidate:(RTC_OBJC_TYPE(RTCIceCandidate) *)candidate {
    dispatch_async(dispatch_get_main_queue(), ^{
        if (peerConnection != self.peerConnection || self.callState == EnpuRtcCallStateIdle) {
            return;
        }
        [self sendSignal:@{
            @"type": @"call.ice",
            @"callId": self.currentCallId,
            @"to": self.peerUid,
            @"candidate": @{
                @"candidate": candidate.sdp ?: @"",
                @"sdpMid": candidate.sdpMid ?: @"",
                @"sdpMLineIndex": @(candidate.sdpMLineIndex),
            },
        }];
    });
}

- (void)peerConnection:(RTC_OBJC_TYPE(RTCPeerConnection) *)peerConnection
didRemoveIceCandidates:(NSArray<RTC_OBJC_TYPE(RTCIceCandidate) *> *)candidates {
}

- (void)peerConnection:(RTC_OBJC_TYPE(RTCPeerConnection) *)peerConnection
    didOpenDataChannel:(RTC_OBJC_TYPE(RTCDataChannel) *)dataChannel {
}

- (void)attachRemoteTrackIfNeeded:(nullable RTC_OBJC_TYPE(RTCMediaStreamTrack) *)track {
    if (!track) {
        return;
    }
    if ([track.kind isEqualToString:kRTCMediaStreamTrackKindVideo] && [track isKindOfClass:[RTC_OBJC_TYPE(RTCVideoTrack) class]]) {
        RTC_OBJC_TYPE(RTCVideoTrack) *videoTrack = (RTC_OBJC_TYPE(RTCVideoTrack) *)track;
        if (self.remoteVideoTrack && [self.remoteVideoTrack isEqual:videoTrack]) {
            return;
        }
        if (self.remoteVideoTrack && self.callVC) {
            [self.remoteVideoTrack removeRenderer:self.callVC.remoteVideoView];
        }
        self.remoteVideoTrack = videoTrack;
        if (self.callVC) {
            [self.callVC loadViewIfNeeded];
            [self.remoteVideoTrack addRenderer:self.callVC.remoteVideoView];
        }
    }
}

- (void)peerConnection:(RTC_OBJC_TYPE(RTCPeerConnection) *)peerConnection
didStartReceivingOnTransceiver:(RTC_OBJC_TYPE(RTCRtpTransceiver) *)transceiver {
    RTC_OBJC_TYPE(RTCMediaStreamTrack) *track = transceiver.receiver.track;
    dispatch_async(dispatch_get_main_queue(), ^{
        if (peerConnection != self.peerConnection || self.callState == EnpuRtcCallStateIdle) {
            return;
        }
        [self attachRemoteTrackIfNeeded:track];
    });
}

- (void)peerConnection:(RTC_OBJC_TYPE(RTCPeerConnection) *)peerConnection
        didAddReceiver:(RTC_OBJC_TYPE(RTCRtpReceiver) *)rtpReceiver
               streams:(NSArray<RTC_OBJC_TYPE(RTCMediaStream) *> *)mediaStreams {
    RTC_OBJC_TYPE(RTCMediaStreamTrack) *track = rtpReceiver.track;
    dispatch_async(dispatch_get_main_queue(), ^{
        if (peerConnection != self.peerConnection || self.callState == EnpuRtcCallStateIdle) {
            return;
        }
        [self attachRemoteTrackIfNeeded:track];
    });
}

#pragma mark - 主叫通话摘要消息 & 清理

- (void)sendCallerSummaryForCallId:(NSString *)callId
                           peerUid:(NSString *)peerUid
                           isVideo:(BOOL)isVideo
                            detail:(NSString *)detail {
    if (peerUid.length == 0 || callId.length == 0 || [self.summarySentForCall isEqualToString:callId]) {
        return;
    }
    self.summarySentForCall = callId;
    NSString *prefix = isVideo ? @"[视频通话]" : @"[语音通话]";
    NSString *text = [NSString stringWithFormat:@"%@ %@", prefix, detail ?: @"已结束"];
    WKTextContent *content = [[WKTextContent alloc] initWithContent:text];
    WKChannel *channel = [WKChannel personWithChannelID:peerUid];
    [[WKSDK shared].chatManager sendMessage:content channel:channel];
}

- (void)closePeerConnection {
    if (self.remoteVideoTrack && self.callVC) {
        [self.remoteVideoTrack removeRenderer:self.callVC.remoteVideoView];
    }
    self.remoteVideoTrack = nil;

    if (self.peerConnection) {
        self.peerConnection.delegate = nil;
        [self.peerConnection close];
        self.peerConnection = nil;
    }
    self.hasRemoteDescription = NO;
    self.settingUpPeerConnection = NO;
}

- (void)cleanupCallWithToast:(nullable NSString *)toastText {
    [self stopRingtone];
    [self.durationTimer invalidate];
    self.durationTimer = nil;

    if (self.localVideoTrack && self.callVC) {
        [self.localVideoTrack removeRenderer:self.callVC.localVideoView];
    }
    if (self.videoCapturer) {
        [self.videoCapturer stopCapture];
        self.videoCapturer = nil;
    }

    [self closePeerConnection];

    self.localVideoTrack = nil;
    self.localVideoSource = nil;
    self.localAudioTrack = nil;
    self.pendingRemoteOffer = nil;
    [self.pendingCandidates removeAllObjects];

    [self deactivateAudioSession];

    self.callState = EnpuRtcCallStateIdle;
    self.currentCallId = @"";
    self.peerUid = @"";
    self.peerName = @"";
    self.peerAvatar = @"";
    self.isVideoCall = NO;
    self.isCaller = NO;
    self.isMuted = NO;
    self.isSpeakerOn = NO;
    self.usingFrontCamera = YES;
    self.elapsedSec = 0;
    self.errorText = nil;

    [UIApplication sharedApplication].idleTimerDisabled = NO;

    EnpuCallViewController *vcToDismiss = self.callVC;
    self.callVC = nil;
    if (vcToDismiss && vcToDismiss.presentingViewController) {
        [vcToDismiss dismissViewControllerAnimated:YES completion:^{
            if (toastText.length > 0) {
                enpuRtcShowToast(toastText);
            }
        }];
    } else if (toastText.length > 0) {
        enpuRtcShowToast(toastText);
    }
}

#pragma mark - 多人群通话流程（选人、发起、来电振铃、WKWebView 会议室与群顶状态条）

- (NSString *)enpuRtcGroupMyDisplayName {
    NSString *uid = [WKApp shared].loginInfo.uid ?: @"";
    NSString *name = [WKApp shared].loginInfo.extra[@"name"];
    if ([name isKindOfClass:[NSString class]] && name.length > 0) {
        return name;
    }
    return uid.length > 0 ? uid : @"同事";
}

- (NSString *)enpuRtcGroupRoomUrlWithRoomId:(NSString *)roomId
                                  channelId:(NSString *)channelId
                                    isVideo:(BOOL)isVideo {
    NSString *origin = [self apiOrigin];
    NSString *uid = [WKApp shared].loginInfo.uid ?: @"";
    NSString *token = [WKApp shared].loginInfo.token ?: @"";
    NSString *name = [self enpuRtcGroupMyDisplayName];
    return [NSString stringWithFormat:@"%@/rtc-web/?room_id=%@&channel_id=%@&call_type=%@&uid=%@&token=%@&name=%@&api=%@&platform=ios&embedded=1",
            origin,
            enpuRtcQueryEncode(roomId),
            enpuRtcQueryEncode(channelId),
            isVideo ? @"video" : @"audio",
            enpuRtcQueryEncode(uid),
            enpuRtcQueryEncode(token),
            enpuRtcQueryEncode(name),
            enpuRtcQueryEncode(origin)];
}

- (void)startGroupCallWithChannel:(WKChannel *)channel isVideo:(BOOL)isVideo {
    NSString *groupNo = channel.channelId ?: @"";
    NSString *origin = [self apiOrigin];
    NSString *uid = [WKApp shared].loginInfo.uid ?: @"";
    NSString *token = [WKApp shared].loginInfo.token ?: @"";
    if (groupNo.length == 0 || origin.length == 0 || uid.length == 0 || token.length == 0) {
        return;
    }

    WKChannelInfo *info = [[WKSDK shared].channelManager getChannelInfo:channel];
    NSString *groupName = info.displayName.length > 0 ? info.displayName : (info.name.length > 0 ? info.name : @"群聊通话");

    NSString *activeUrlStr = [NSString stringWithFormat:@"%@/v1/rtc/rooms/active?channel_id=%@&uid=%@",
                              origin, enpuRtcQueryEncode(groupNo), enpuRtcQueryEncode(uid)];
    NSMutableURLRequest *req = [NSMutableURLRequest requestWithURL:[NSURL URLWithString:activeUrlStr]];
    [req setValue:token forHTTPHeaderField:@"token"];
    [req setValue:uid forHTTPHeaderField:@"X-RTC-UID"];

    __weak typeof(self) weakSelf = self;
    [[[NSURLSession sharedSession] dataTaskWithRequest:req completionHandler:^(NSData * _Nullable data, NSURLResponse * _Nullable response, NSError * _Nullable error) {
        NSDictionary *activeRoom = nil;
        if (!error && data) {
            id obj = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
            if ([obj isKindOfClass:[NSDictionary class]] && [obj[@"hasActive"] boolValue]) {
                NSDictionary *r = obj[@"room"];
                if ([r isKindOfClass:[NSDictionary class]] && [r[@"roomId"] isKindOfClass:[NSString class]]) {
                    activeRoom = r;
                }
            }
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            __strong typeof(weakSelf) strongSelf = weakSelf;
            if (!strongSelf) return;
            if (activeRoom) {
                NSString *rid = activeRoom[@"roomId"];
                BOOL rVideo = [activeRoom[@"callType"] isKindOfClass:[NSString class]] && [activeRoom[@"callType"] isEqualToString:@"video"];
                NSInteger pCount = [activeRoom[@"participantCount"] integerValue];
                [strongSelf openGroupRoomDirectlyWithRoomId:rid
                                                  channelId:groupNo
                                                  groupName:groupName
                                                    isVideo:rVideo
                                           participantCount:pCount];
            } else {
                [strongSelf fetchMembersAndPresentGroupPickerForGroupNo:groupNo groupName:groupName isVideo:isVideo];
            }
        });
    }] resume];
}

- (void)fetchMembersAndPresentGroupPickerForGroupNo:(NSString *)groupNo
                                          groupName:(NSString *)groupName
                                            isVideo:(BOOL)isVideo {
    NSString *origin = [self apiOrigin];
    NSString *uid = [WKApp shared].loginInfo.uid ?: @"";
    NSString *token = [WKApp shared].loginInfo.token ?: @"";
    NSString *urlStr = [NSString stringWithFormat:@"%@/v1/rtc/groups/%@/members?uid=%@",
                        origin, enpuRtcQueryEncode(groupNo), enpuRtcQueryEncode(uid)];
    NSMutableURLRequest *req = [NSMutableURLRequest requestWithURL:[NSURL URLWithString:urlStr]];
    [req setValue:token forHTTPHeaderField:@"token"];
    [req setValue:uid forHTTPHeaderField:@"X-RTC-UID"];

    __weak typeof(self) weakSelf = self;
    [[[NSURLSession sharedSession] dataTaskWithRequest:req completionHandler:^(NSData * _Nullable data, NSURLResponse * _Nullable response, NSError * _Nullable error) {
        NSMutableArray<NSDictionary *> *members = [NSMutableArray array];
        if (!error && data) {
            id obj = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
            if ([obj isKindOfClass:[NSDictionary class]] && [obj[@"members"] isKindOfClass:[NSArray class]]) {
                for (id item in (NSArray *)obj[@"members"]) {
                    if ([item isKindOfClass:[NSDictionary class]]) {
                        NSString *mUid = [item[@"uid"] isKindOfClass:[NSString class]] ? item[@"uid"] : @"";
                        if (mUid.length > 0 && ![mUid isEqualToString:uid]) {
                            [members addObject:(NSDictionary *)item];
                        }
                    }
                }
            }
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            __strong typeof(weakSelf) strongSelf = weakSelf;
            if (!strongSelf) return;
            UIViewController *topVC = enpuRtcTopViewController();
            if (!topVC) return;
            EnpuRtcGroupMemberPickerVC *picker = [[EnpuRtcGroupMemberPickerVC alloc] initWithGroupNo:groupNo
                                                                                           groupName:groupName
                                                                                             isVideo:isVideo
                                                                                             members:members];
            picker.modalPresentationStyle = UIModalPresentationFullScreen;
            picker.onConfirm = ^(NSArray<NSString *> *selectedUids) {
                [strongSelf createGroupRoomForGroupNo:groupNo groupName:groupName isVideo:isVideo inviteUids:selectedUids];
            };
            [topVC presentViewController:picker animated:YES completion:nil];
        });
    }] resume];
}

- (void)createGroupRoomForGroupNo:(NSString *)groupNo
                        groupName:(NSString *)groupName
                          isVideo:(BOOL)isVideo
                       inviteUids:(NSArray<NSString *> *)inviteUids {
    NSString *origin = [self apiOrigin];
    NSString *uid = [WKApp shared].loginInfo.uid ?: @"";
    NSString *token = [WKApp shared].loginInfo.token ?: @"";
    NSURL *url = [NSURL URLWithString:[NSString stringWithFormat:@"%@/v1/rtc/rooms", origin]];
    if (!url) return;

    NSDictionary *payload = @{
        @"uid": uid,
        @"channelId": groupNo,
        @"groupName": groupName,
        @"callType": isVideo ? @"video" : @"audio",
        @"callerName": [self enpuRtcGroupMyDisplayName],
        @"inviteUids": inviteUids ?: @[],
    };
    NSData *bodyData = [NSJSONSerialization dataWithJSONObject:payload options:0 error:nil];
    NSMutableURLRequest *req = [NSMutableURLRequest requestWithURL:url];
    req.HTTPMethod = @"POST";
    req.HTTPBody = bodyData;
    [req setValue:@"application/json" forHTTPHeaderField:@"Content-Type"];
    [req setValue:token forHTTPHeaderField:@"token"];
    [req setValue:uid forHTTPHeaderField:@"X-RTC-UID"];

    __weak typeof(self) weakSelf = self;
    [[[NSURLSession sharedSession] dataTaskWithRequest:req completionHandler:^(NSData * _Nullable data, NSURLResponse * _Nullable response, NSError * _Nullable error) {
        if (error || !data) {
            enpuRtcShowToast(@"发起群通话失败，请检查网络");
            return;
        }
        id obj = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
        if (![obj isKindOfClass:[NSDictionary class]] || ![obj[@"room"] isKindOfClass:[NSDictionary class]]) {
            NSString *msg = ([obj isKindOfClass:[NSDictionary class]] && [obj[@"msg"] isKindOfClass:[NSString class]])
                ? obj[@"msg"] : @"发起群通话失败";
            enpuRtcShowToast(msg);
            return;
        }
        NSDictionary *room = obj[@"room"];
        NSString *rid = [room[@"roomId"] isKindOfClass:[NSString class]] ? room[@"roomId"] : @"";
        NSInteger pCount = [room[@"participantCount"] integerValue];
        if (rid.length == 0) return;
        dispatch_async(dispatch_get_main_queue(), ^{
            __strong typeof(weakSelf) strongSelf = weakSelf;
            if (!strongSelf) return;
            strongSelf.activeGroupRoomsByChannel[groupNo] = room;
            [strongSelf openGroupRoomDirectlyWithRoomId:rid
                                              channelId:groupNo
                                              groupName:groupName
                                                isVideo:isVideo
                                       participantCount:pCount];
        });
    }] resume];
}

- (void)openGroupRoomDirectlyWithRoomId:(NSString *)roomId
                              channelId:(NSString *)channelId
                              groupName:(NSString *)groupName
                                isVideo:(BOOL)isVideo
                       participantCount:(NSInteger)participantCount {
    __weak typeof(self) weakSelf = self;
    [self requestMediaPermissionsForVideo:isVideo completion:^(BOOL audioGranted, BOOL videoGranted) {
        __strong typeof(weakSelf) strongSelf = weakSelf;
        if (!strongSelf) return;
        if (!audioGranted) {
            enpuRtcShowToast(@"未授权麦克风，将以听讲模式加入群通话");
        }
        UIViewController *topVC = enpuRtcTopViewController();
        if (!topVC) return;

        [strongSelf removeGroupBanner];
        strongSelf.activeGroupRoomId = roomId;
        strongSelf.activeGroupChannelId = channelId;

        EnpuRtcGroupCallVC *vc = [[EnpuRtcGroupCallVC alloc] initWithRoomId:roomId
                                                                  channelId:channelId
                                                                  groupName:groupName
                                                                 callerName:@""
                                                                    isVideo:isVideo
                                                                 isIncoming:NO
                                                           participantCount:participantCount];
        vc.modalPresentationStyle = UIModalPresentationFullScreen;
        vc.onLeft = ^(NSString *leftRoomId) {
            if ([strongSelf.activeGroupRoomId isEqualToString:leftRoomId]) {
                strongSelf.activeGroupRoomId = @"";
                strongSelf.activeGroupChannelId = @"";
            }
            strongSelf.groupCallVC = nil;
            [strongSelf syncTopGroupConversationBanner];
        };
        strongSelf.groupCallVC = vc;
        NSString *roomUrl = [strongSelf enpuRtcGroupRoomUrlWithRoomId:roomId channelId:channelId isVideo:isVideo];
        [topVC presentViewController:vc animated:YES completion:^{
            [vc enterWebRtcRoomWithUrl:roomUrl];
        }];
    }];
}

- (void)presentGroupIncomingRoomId:(NSString *)roomId
                         channelId:(NSString *)channelId
                         groupName:(NSString *)groupName
                        callerName:(NSString *)callerName
                           isVideo:(BOOL)isVideo
                  participantCount:(NSInteger)participantCount {
    UIViewController *topVC = enpuRtcTopViewController();
    if (!topVC) return;

    __weak typeof(self) weakSelf = self;
    EnpuRtcGroupCallVC *vc = [[EnpuRtcGroupCallVC alloc] initWithRoomId:roomId
                                                              channelId:channelId
                                                              groupName:groupName
                                                             callerName:callerName
                                                                isVideo:isVideo
                                                             isIncoming:YES
                                                       participantCount:participantCount];
    vc.modalPresentationStyle = UIModalPresentationFullScreen;
    vc.onReject = ^(NSString *rejectedRoomId) {
        __strong typeof(weakSelf) strongSelf = weakSelf;
        if (!strongSelf) return;
        [strongSelf stopRingtone];
        strongSelf.groupCallVC = nil;
        [strongSelf sendGroupRejectForRoomId:rejectedRoomId];
    };
    vc.onAccept = ^(EnpuRtcGroupCallVC *callVC) {
        __strong typeof(weakSelf) strongSelf = weakSelf;
        if (!strongSelf) return;
        [strongSelf stopRingtone];
        [strongSelf requestMediaPermissionsForVideo:isVideo completion:^(BOOL audioGranted, BOOL videoGranted) {
            strongSelf.activeGroupRoomId = roomId;
            strongSelf.activeGroupChannelId = channelId;
            NSString *roomUrl = [strongSelf enpuRtcGroupRoomUrlWithRoomId:roomId channelId:channelId isVideo:isVideo];
            [callVC enterWebRtcRoomWithUrl:roomUrl];
        }];
    };
    vc.onLeft = ^(NSString *leftRoomId) {
        __strong typeof(weakSelf) strongSelf = weakSelf;
        if (!strongSelf) return;
        if ([strongSelf.activeGroupRoomId isEqualToString:leftRoomId]) {
            strongSelf.activeGroupRoomId = @"";
            strongSelf.activeGroupChannelId = @"";
        }
        strongSelf.groupCallVC = nil;
        [strongSelf syncTopGroupConversationBanner];
    };
    self.groupCallVC = vc;
    [self startRingtoneIncoming:YES];
    [topVC presentViewController:vc animated:YES completion:nil];
}

- (void)sendGroupRejectForRoomId:(NSString *)roomId {
    NSString *origin = [self apiOrigin];
    NSString *uid = [WKApp shared].loginInfo.uid ?: @"";
    NSString *token = [WKApp shared].loginInfo.token ?: @"";
    if (origin.length == 0 || uid.length == 0 || token.length == 0 || roomId.length == 0) return;
    NSURL *url = [NSURL URLWithString:[NSString stringWithFormat:@"%@/v1/rtc/rooms/%@/reject", origin, enpuRtcQueryEncode(roomId)]];
    if (!url) return;
    NSMutableURLRequest *req = [NSMutableURLRequest requestWithURL:url];
    req.HTTPMethod = @"POST";
    req.HTTPBody = [NSJSONSerialization dataWithJSONObject:@{@"uid": uid, @"reason": @"rejected"} options:0 error:nil];
    [req setValue:@"application/json" forHTTPHeaderField:@"Content-Type"];
    [req setValue:token forHTTPHeaderField:@"token"];
    [req setValue:uid forHTTPHeaderField:@"X-RTC-UID"];
    [[[NSURLSession sharedSession] dataTaskWithRequest:req completionHandler:^(__unused NSData *d, __unused NSURLResponse *r, __unused NSError *e) {}] resume];
}

- (void)removeGroupBanner {
    if (self.groupBannerButton) {
        [self.groupBannerButton removeFromSuperview];
        self.groupBannerButton = nil;
    }
    self.groupBannerChannelId = @"";
}

- (void)syncTopGroupConversationBanner {
    if (self.isInGroupRoom || self.callState != EnpuRtcCallStateIdle) {
        [self removeGroupBanner];
        return;
    }
    UIViewController *topVC = [WKNavigationManager shared].topViewController;
    if (!topVC || ![NSStringFromClass([topVC class]) isEqualToString:@"WKConversationVC"]) {
        [self removeGroupBanner];
        return;
    }
    WKChannel *ch = nil;
    @try {
        id val = [topVC valueForKey:@"channel"];
        if ([val isKindOfClass:[WKChannel class]]) {
            ch = (WKChannel *)val;
        }
    } @catch (__unused NSException *ex) {}

    if (!ch || ch.channelType != WK_GROUP || ch.channelId.length == 0) {
        [self removeGroupBanner];
        return;
    }

    NSString *groupNo = ch.channelId;
    NSDictionary *cached = self.activeGroupRoomsByChannel[groupNo];
    if (cached && [cached[@"roomId"] isKindOfClass:[NSString class]] && [cached[@"roomId"] length] > 0) {
        [self showGroupBannerOnViewController:topVC channelId:groupNo roomDict:cached];
    } else {
        [self removeGroupBanner];
    }

    // 异步刷新服务端实时活跃房间状态
    NSString *origin = [self apiOrigin];
    NSString *uid = [WKApp shared].loginInfo.uid ?: @"";
    NSString *token = [WKApp shared].loginInfo.token ?: @"";
    if (origin.length == 0 || uid.length == 0 || token.length == 0) return;

    NSString *urlStr = [NSString stringWithFormat:@"%@/v1/rtc/rooms/active?channel_id=%@&uid=%@",
                        origin, enpuRtcQueryEncode(groupNo), enpuRtcQueryEncode(uid)];
    NSMutableURLRequest *req = [NSMutableURLRequest requestWithURL:[NSURL URLWithString:urlStr]];
    [req setValue:token forHTTPHeaderField:@"token"];
    [req setValue:uid forHTTPHeaderField:@"X-RTC-UID"];
    __weak typeof(self) weakSelf = self;
    [[[NSURLSession sharedSession] dataTaskWithRequest:req completionHandler:^(NSData * _Nullable data, NSURLResponse * _Nullable response, NSError * _Nullable error) {
        if (error || !data) return;
        id obj = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
        if (![obj isKindOfClass:[NSDictionary class]]) return;
        dispatch_async(dispatch_get_main_queue(), ^{
            __strong typeof(weakSelf) strongSelf = weakSelf;
            if (!strongSelf) return;
            if ([obj[@"hasActive"] boolValue] && [obj[@"room"] isKindOfClass:[NSDictionary class]]) {
                strongSelf.activeGroupRoomsByChannel[groupNo] = obj[@"room"];
                UIViewController *curTop = [WKNavigationManager shared].topViewController;
                if (curTop == topVC) {
                    [strongSelf showGroupBannerOnViewController:curTop channelId:groupNo roomDict:obj[@"room"]];
                }
            } else {
                [strongSelf.activeGroupRoomsByChannel removeObjectForKey:groupNo];
                if ([strongSelf.groupBannerChannelId isEqualToString:groupNo]) {
                    [strongSelf removeGroupBanner];
                }
            }
        });
    }] resume];
}

- (void)showGroupBannerOnViewController:(UIViewController *)vc channelId:(NSString *)channelId roomDict:(NSDictionary *)roomDict {
    [self removeGroupBanner];
    BOOL isVideo = [roomDict[@"callType"] isKindOfClass:[NSString class]] && [roomDict[@"callType"] isEqualToString:@"video"];
    NSInteger count = [roomDict[@"participantCount"] integerValue];
    NSString *title = [NSString stringWithFormat:@"🔊 群%@通话进行中（%ld人） · 点击加入",
                       isVideo ? @"视频" : @"语音", (long)MAX(1, count)];

    UIButton *btn = [UIButton buttonWithType:UIButtonTypeSystem];
    [btn setTitle:title forState:UIControlStateNormal];
    [btn setTitleColor:[UIColor whiteColor] forState:UIControlStateNormal];
    btn.titleLabel.font = [UIFont systemFontOfSize:13.0 weight:UIFontWeightSemibold];
    btn.backgroundColor = enpuRtcColorHex(0x4A90E2, 0.96);
    btn.layer.cornerRadius = 18.0;
    btn.layer.shadowColor = [UIColor blackColor].CGColor;
    btn.layer.shadowOpacity = 0.22;
    btn.layer.shadowRadius = 8.0;
    btn.layer.shadowOffset = CGSizeMake(0.0, 4.0);
    CGFloat w = vc.view.bounds.size.width;
    CGFloat topY = vc.view.safeAreaInsets.top + 54.0;
    CGFloat pillW = MIN(w - 32.0, 290.0);
    btn.frame = CGRectMake((w - pillW) * 0.5, topY, pillW, 36.0);
    [btn addTarget:self action:@selector(handleGroupBannerTap) forControlEvents:UIControlEventTouchUpInside];
    [vc.view addSubview:btn];
    self.groupBannerButton = btn;
    self.groupBannerChannelId = channelId;
}

- (void)handleGroupBannerTap {
    if (self.groupBannerChannelId.length == 0) return;
    NSDictionary *roomDict = self.activeGroupRoomsByChannel[self.groupBannerChannelId];
    if (!roomDict) return;
    NSString *rid = [roomDict[@"roomId"] isKindOfClass:[NSString class]] ? roomDict[@"roomId"] : @"";
    if (rid.length == 0) return;
    NSString *groupName = [roomDict[@"groupName"] isKindOfClass:[NSString class]] ? roomDict[@"groupName"] : @"群聊通话";
    BOOL isVideo = [roomDict[@"callType"] isKindOfClass:[NSString class]] && [roomDict[@"callType"] isEqualToString:@"video"];
    NSInteger count = [roomDict[@"participantCount"] integerValue];
    [self openGroupRoomDirectlyWithRoomId:rid
                                channelId:self.groupBannerChannelId
                                groupName:groupName
                                  isVideo:isVideo
                         participantCount:count];
}

@end

NS_ASSUME_NONNULL_END
