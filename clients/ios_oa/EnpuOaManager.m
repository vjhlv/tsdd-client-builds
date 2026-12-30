//
//  EnpuOaManager.m
//  恩普内部通信（方案B · 雾光淡蓝 #4A90E2）iOS 原生审批工作台与企业组织架构桥接实现
//

#import "EnpuOaManager.h"
#import <WebKit/WebKit.h>
#import <Security/Security.h>
#import <WuKongBase/WuKongBase.h>
#import <objc/message.h>

#ifndef ENPU_INTERNAL_CA_DER_B64
#define ENPU_INTERNAL_CA_DER_B64 @""
#endif
#ifndef ENPU_TRUSTED_SERVER_HOST
#define ENPU_TRUSTED_SERVER_HOST @""
#endif

NS_ASSUME_NONNULL_BEGIN

static BOOL enpuOaEvaluateChallenge(NSURLAuthenticationChallenge *challenge, NSURLCredential * _Nullable * _Nullable outCred) {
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

static NSString * const kEnpuOaScriptHandlerName = @"enpuOaBridge";
static NSString * const kEnpuOaApprovalBotUid = @"u_enpu_approval";

static WKProcessPool *enpuOaSharedProcessPool(void) {
    static WKProcessPool *pool = nil;
    static dispatch_once_t onceToken;
    dispatch_once(&onceToken, ^{
        pool = [[WKProcessPool alloc] init];
    });
    return pool;
}

#pragma mark - 内部静态辅助函数（独立 enpuOa 前缀避免 Unity Build 符号冲突）

static UIColor *enpuOaColorHex(uint32_t hex, CGFloat alpha) {
    CGFloat r = (CGFloat)((hex >> 16) & 0xFF) / 255.0;
    CGFloat g = (CGFloat)((hex >> 8) & 0xFF) / 255.0;
    CGFloat b = (CGFloat)(hex & 0xFF) / 255.0;
    return [UIColor colorWithRed:r green:g blue:b alpha:alpha];
}

static NSString *enpuOaQueryEncode(NSString *value) {
    if (value.length == 0) {
        return @"";
    }
    NSMutableCharacterSet *allowed = [[NSCharacterSet URLQueryAllowedCharacterSet] mutableCopy];
    [allowed removeCharactersInString:@"&=+#?/:@% "];
    return [value stringByAddingPercentEncodingWithAllowedCharacters:allowed] ?: @"";
}

static UIImage *enpuOaRenderBadgeIcon(NSString *symbolName, CGFloat size, CGFloat cornerRadius, CGFloat symbolPt) {
    UIGraphicsImageRendererFormat *fmt = [UIGraphicsImageRendererFormat defaultFormat];
    fmt.opaque = NO;
    UIGraphicsImageRenderer *renderer = [[UIGraphicsImageRenderer alloc] initWithSize:CGSizeMake(size, size) format:fmt];
    return [renderer imageWithActions:^(UIGraphicsImageRendererContext * _Nonnull ctx) {
        CGRect rect = CGRectMake(0.0, 0.0, size, size);
        UIBezierPath *bg = [UIBezierPath bezierPathWithRoundedRect:rect cornerRadius:cornerRadius];
        [enpuOaColorHex(0x4A90E2, 1.0) setFill];
        [bg fill];

        UIImageSymbolConfiguration *cfg = [UIImageSymbolConfiguration configurationWithPointSize:symbolPt weight:UIImageSymbolWeightSemibold];
        UIImage *raw = [UIImage systemImageNamed:symbolName withConfiguration:cfg];
        if (!raw) {
            raw = [UIImage systemImageNamed:@"checkmark.circle.fill" withConfiguration:cfg];
        }
        UIImage *tinted = [raw imageWithTintColor:[UIColor whiteColor] renderingMode:UIImageRenderingModeAlwaysOriginal];
        if (tinted) {
            CGSize s = tinted.size;
            [tinted drawInRect:CGRectMake((size - s.width) * 0.5, (size - s.height) * 0.5, s.width, s.height)];
        }
    }];
}

static UIWindow * _Nullable enpuOaKeyWindow(void) {
    for (UIScene *scene in [UIApplication sharedApplication].connectedScenes) {
        if (scene.activationState == UISceneActivationStateForegroundActive && [scene isKindOfClass:[UIWindowScene class]]) {
            UIWindowScene *ws = (UIWindowScene *)scene;
            for (UIWindow *win in ws.windows) {
                if (win.isKeyWindow && !win.isHidden) {
                    return win;
                }
            }
            if (ws.windows.firstObject) {
                return ws.windows.firstObject;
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

static UIViewController * _Nullable enpuOaTopViewController(void) {
    UIWindow *win = enpuOaKeyWindow();
    UIViewController *top = win.rootViewController;
    while (top.presentedViewController && !top.presentedViewController.isBeingDismissed) {
        top = top.presentedViewController;
    }
    return top ?: [WKNavigationManager shared].topViewController;
}

#pragma mark - 弱引用 WKScriptMessageHandler 代理（防止 WKUserContentController 循环引用）

@interface EnpuOaWeakScriptHandler : NSObject <WKScriptMessageHandler>
@property (nonatomic, weak, nullable) id<WKScriptMessageHandler> target;
- (instancetype)initWithTarget:(id<WKScriptMessageHandler>)target;
@end

@implementation EnpuOaWeakScriptHandler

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

#pragma mark - 聊天底部输入栏功能项（支持从任意聊天快速打开审批工作台/企业组织架构）

@interface EnpuOaPanelFuncItem : WKPanelDefaultFuncItem
@property (nonatomic, copy) NSString *targetTab;
- (instancetype)initWithTab:(NSString *)tab sort:(NSInteger)sort;
@end

@implementation EnpuOaPanelFuncItem

- (instancetype)initWithTab:(NSString *)tab sort:(NSInteger)sort {
    self = [super init];
    if (self) {
        _targetTab = [tab copy];
        self.sort = sort;
    }
    return self;
}

- (NSString *)sid {
    return [self.targetTab isEqualToString:@"org"] ? @"apm.enpu.oa.org" : @"apm.enpu.oa.approval";
}

- (NSString *)title {
    return [self.targetTab isEqualToString:@"org"] ? @"组织架构" : @"审批工作台";
}

- (UIImage *)itemIcon {
    NSString *sym = [self.targetTab isEqualToString:@"org"] ? @"person.3.fill" : @"checkmark.seal.fill";
    return enpuOaRenderBadgeIcon(sym, 28.0, 7.0, 13.5);
}

- (BOOL)support:(id<WKConversationContext>)context {
    return context != nil;
}

- (void)onPressed:(UIButton *)btn {
    [[EnpuOaManager shared] presentWorkspaceWithTab:self.targetTab instanceId:0];
}

@end

#pragma mark - 免登审批工作台与组织架构 WKWebView 控制器

@interface EnpuOaWebViewController : UIViewController <WKScriptMessageHandler, WKNavigationDelegate, WKUIDelegate>

@property (nonatomic, copy) NSString *currentTab;
@property (nonatomic, assign) NSInteger initialInstanceId;
@property (nonatomic, strong) UIView *headerBar;
@property (nonatomic, strong) UISegmentedControl *tabSegment;
@property (nonatomic, strong) UIProgressView *progressView;
@property (nonatomic, strong) WKWebView *webView;

- (instancetype)initWithTab:(NSString *)tab instanceId:(NSInteger)instanceId;
- (void)switchToTab:(NSString *)tab instanceId:(NSInteger)instanceId;

@end

@implementation EnpuOaWebViewController

- (instancetype)initWithTab:(NSString *)tab instanceId:(NSInteger)instanceId {
    self = [super init];
    if (self) {
        _currentTab = ([tab.lowercaseString isEqualToString:@"org"]) ? @"org" : @"approval";
        _initialInstanceId = instanceId;
    }
    return self;
}

- (UIStatusBarStyle)preferredStatusBarStyle {
    return UIStatusBarStyleLightContent;
}

- (void)dealloc {
    if (_webView) {
        @try {
            [_webView removeObserver:self forKeyPath:@"estimatedProgress"];
        } @catch (__unused NSException *ex) {}
        [_webView.configuration.userContentController removeScriptMessageHandlerForName:kEnpuOaScriptHandlerName];
        _webView.navigationDelegate = nil;
        _webView.UIDelegate = nil;
    }
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = enpuOaColorHex(0xEFF3F8, 1.0);

    // 1. 方案B (#4A90E2) 顶部沉浸导航栏 + 审批/组织架构分段切换器
    self.headerBar = [[UIView alloc] init];
    self.headerBar.backgroundColor = enpuOaColorHex(0x4A90E2, 1.0);
    [self.view addSubview:self.headerBar];

    UIButton *backBtn = [UIButton buttonWithType:UIButtonTypeSystem];
    [backBtn setTitle:@"返回" forState:UIControlStateNormal];
    [backBtn setTitleColor:[UIColor whiteColor] forState:UIControlStateNormal];
    backBtn.titleLabel.font = [UIFont systemFontOfSize:15.0 weight:UIFontWeightMedium];
    UIImageSymbolConfiguration *backSymCfg = [UIImageSymbolConfiguration configurationWithPointSize:15.0 weight:UIImageSymbolWeightSemibold];
    [backBtn setImage:[UIImage systemImageNamed:@"chevron.left" withConfiguration:backSymCfg] forState:UIControlStateNormal];
    backBtn.tintColor = [UIColor whiteColor];
    backBtn.tag = 1001;
    [backBtn addTarget:self action:@selector(handleBackTap) forControlEvents:UIControlEventTouchUpInside];
    [self.headerBar addSubview:backBtn];

    self.tabSegment = [[UISegmentedControl alloc] initWithItems:@[@"审批工作台", @"企业组织架构"]];
    self.tabSegment.selectedSegmentIndex = [self.currentTab isEqualToString:@"org"] ? 1 : 0;
    if (@available(iOS 13.0, *)) {
        self.tabSegment.selectedSegmentTintColor = [UIColor whiteColor];
        self.tabSegment.backgroundColor = [UIColor colorWithWhite:1.0 alpha:0.20];
        [self.tabSegment setTitleTextAttributes:@{
            NSForegroundColorAttributeName: [UIColor whiteColor],
            NSFontAttributeName: [UIFont systemFontOfSize:13.0 weight:UIFontWeightMedium]
        } forState:UIControlStateNormal];
        [self.tabSegment setTitleTextAttributes:@{
            NSForegroundColorAttributeName: enpuOaColorHex(0x2B6CB0, 1.0),
            NSFontAttributeName: [UIFont systemFontOfSize:13.0 weight:UIFontWeightSemibold]
        } forState:UIControlStateSelected];
    }
    [self.tabSegment addTarget:self action:@selector(handleSegmentChanged:) forControlEvents:UIControlEventValueChanged];
    [self.headerBar addSubview:self.tabSegment];

    UIButton *closeBtn = [UIButton buttonWithType:UIButtonTypeSystem];
    [closeBtn setTitle:@"关闭" forState:UIControlStateNormal];
    [closeBtn setTitleColor:[UIColor whiteColor] forState:UIControlStateNormal];
    closeBtn.titleLabel.font = [UIFont systemFontOfSize:15.0 weight:UIFontWeightMedium];
    closeBtn.tag = 1002;
    [closeBtn addTarget:self action:@selector(handleCloseTap) forControlEvents:UIControlEventTouchUpInside];
    [self.headerBar addSubview:closeBtn];

    // 2. 加载进度条
    self.progressView = [[UIProgressView alloc] initWithProgressViewStyle:UIProgressViewStyleBar];
    self.progressView.progressTintColor = enpuOaColorHex(0x2563EB, 1.0);
    self.progressView.trackTintColor = [UIColor clearColor];
    [self.view addSubview:self.progressView];

    // 3. WKWebView + WKScriptMessageHandler (enpuOaBridge)
    WKWebViewConfiguration *cfg = [[WKWebViewConfiguration alloc] init];
    cfg.processPool = enpuOaSharedProcessPool();
    cfg.websiteDataStore = [WKWebsiteDataStore defaultDataStore];
    cfg.allowsInlineMediaPlayback = YES;
    WKUserContentController *ucc = [[WKUserContentController alloc] init];
    [ucc addScriptMessageHandler:[[EnpuOaWeakScriptHandler alloc] initWithTarget:self] name:kEnpuOaScriptHandlerName];
    cfg.userContentController = ucc;

    self.webView = [[WKWebView alloc] initWithFrame:CGRectZero configuration:cfg];
    self.webView.navigationDelegate = self;
    self.webView.UIDelegate = self;
    self.webView.allowsBackForwardNavigationGestures = YES;
    self.webView.backgroundColor = enpuOaColorHex(0xEFF3F8, 1.0);
    self.webView.opaque = NO;
    [self.webView addObserver:self forKeyPath:@"estimatedProgress" options:NSKeyValueObservingOptionNew context:NULL];
    [self.view addSubview:self.webView];

    [self loadWorkspaceURLWithTab:self.currentTab instanceId:self.initialInstanceId];
}

- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    CGFloat w = self.view.bounds.size.width;
    CGFloat h = self.view.bounds.size.height;
    UIEdgeInsets safe = self.view.safeAreaInsets;
    CGFloat navTop = safe.top;
    CGFloat barH = 46.0;

    self.headerBar.frame = CGRectMake(0.0, 0.0, w, navTop + barH);

    UIView *backBtn = [self.headerBar viewWithTag:1001];
    UIView *closeBtn = [self.headerBar viewWithTag:1002];
    backBtn.frame = CGRectMake(8.0, navTop + 5.0, 62.0, 36.0);
    closeBtn.frame = CGRectMake(w - 58.0, navTop + 5.0, 50.0, 36.0);

    CGFloat segW = MIN(220.0, w - 144.0);
    self.tabSegment.frame = CGRectMake((w - segW) * 0.5, navTop + 7.0, segW, 32.0);

    CGFloat contentTop = CGRectGetMaxY(self.headerBar.frame);
    self.progressView.frame = CGRectMake(0.0, contentTop, w, 2.5);
    self.webView.frame = CGRectMake(0.0, contentTop, w, MAX(0.0, h - contentTop));
}

- (void)observeValueForKeyPath:(nullable NSString *)keyPath
                      ofObject:(nullable id)object
                        change:(nullable NSDictionary<NSKeyValueChangeKey,id> *)change
                       context:(nullable void *)context {
    if (object == self.webView && [keyPath isEqualToString:@"estimatedProgress"]) {
        double p = self.webView.estimatedProgress;
        self.progressView.hidden = (p >= 0.99);
        [self.progressView setProgress:(float)p animated:YES];
        return;
    }
    [super observeValueForKeyPath:keyPath ofObject:object change:change context:context];
}

- (NSString *)resolvedApiOrigin {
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

- (void)loadWorkspaceURLWithTab:(NSString *)tab instanceId:(NSInteger)instanceId {
    NSString *origin = [self resolvedApiOrigin];
    NSString *uid = [WKApp shared].loginInfo.uid ?: @"";
    NSString *token = [WKApp shared].loginInfo.token ?: @"";
    if (origin.length == 0 || uid.length == 0 || token.length == 0) {
        return;
    }
    NSString *safeTab = [tab.lowercaseString isEqualToString:@"org"] ? @"org" : @"approval";
    NSMutableString *urlStr = [NSMutableString stringWithFormat:@"%@/oa-web/?embedded=1&tab=%@&uid=%@&token=%@&api=%@",
                               origin,
                               enpuOaQueryEncode(safeTab),
                               enpuOaQueryEncode(uid),
                               enpuOaQueryEncode(token),
                               enpuOaQueryEncode(origin)];
    if (instanceId > 0) {
        [urlStr appendFormat:@"&instance_id=%ld", (long)instanceId];
    }
    NSURL *url = [NSURL URLWithString:urlStr];
    if (url) {
        [self.webView loadRequest:[NSURLRequest requestWithURL:url]];
    }
}

- (void)switchToTab:(NSString *)tab instanceId:(NSInteger)instanceId {
    self.currentTab = [tab.lowercaseString isEqualToString:@"org"] ? @"org" : @"approval";
    self.initialInstanceId = instanceId;
    if (self.isViewLoaded) {
        self.tabSegment.selectedSegmentIndex = [self.currentTab isEqualToString:@"org"] ? 1 : 0;
        [self loadWorkspaceURLWithTab:self.currentTab instanceId:instanceId];
    }
}

- (void)handleSegmentChanged:(UISegmentedControl *)seg {
    NSString *nextTab = (seg.selectedSegmentIndex == 1) ? @"org" : @"approval";
    if (![nextTab isEqualToString:self.currentTab]) {
        self.currentTab = nextTab;
        [self loadWorkspaceURLWithTab:nextTab instanceId:0];
    }
}

- (void)handleBackTap {
    if ([self.webView canGoBack]) {
        [self.webView goBack];
    } else {
        [self handleCloseTap];
    }
}

- (void)handleCloseTap {
    if (self.presentingViewController) {
        [self dismissViewControllerAnimated:YES completion:nil];
    } else if (self.navigationController) {
        [self.navigationController popViewControllerAnimated:YES];
    }
}

#pragma mark - WKScriptMessageHandler (enpuOaBridge)

- (void)userContentController:(WKUserContentController *)userContentController
      didReceiveScriptMessage:(WKScriptMessage *)message {
    if (![message.name isEqualToString:kEnpuOaScriptHandlerName]) {
        return;
    }
    NSDictionary *body = nil;
    if ([message.body isKindOfClass:[NSDictionary class]]) {
        body = (NSDictionary *)message.body;
    } else if ([message.body isKindOfClass:[NSString class]]) {
        NSData *raw = [(NSString *)message.body dataUsingEncoding:NSUTF8StringEncoding];
        if (raw) {
            id parsed = [NSJSONSerialization JSONObjectWithData:raw options:0 error:nil];
            if ([parsed isKindOfClass:[NSDictionary class]]) {
                body = (NSDictionary *)parsed;
            }
        }
    }
    if (!body) {
        return;
    }

    NSString *type = [body[@"type"] isKindOfClass:[NSString class]] ? body[@"type"] : @"";
    if ([type isEqualToString:@"ENPU_OA_OPEN_CHAT"]) {
        NSString *targetUid = [body[@"uid"] isKindOfClass:[NSString class]] ? body[@"uid"] : @"";
        targetUid = [targetUid stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
        if (targetUid.length == 0) {
            return;
        }
        NSString *myUid = [WKApp shared].loginInfo.uid ?: @"";
        if ([targetUid isEqualToString:myUid]) {
            return;
        }
        [self dismissAndOpenPersonChat:targetUid];
    } else if ([type isEqualToString:@"ENPU_OA_BADGE_UPDATE"]) {
        id countVal = body[@"count"];
        if ([countVal respondsToSelector:@selector(integerValue)]) {
            [[EnpuOaManager shared] performSelector:@selector(applyBadgeCount:) withObject:@([countVal integerValue])];
        }
    }
}

- (void)dismissAndOpenPersonChat:(NSString *)targetUid {
    void (^openBlock)(void) = ^{
        WKChannel *channel = [WKChannel personWithChannelID:targetUid];
        if (!channel) {
            return;
        }
        SEL pushSel = NSSelectorFromString(@"pushConversation:");
        if ([[WKApp shared] respondsToSelector:pushSel]) {
            ((void (*)(id, SEL, id))objc_msgSend)([WKApp shared], pushSel, channel);
            return;
        }
        Class convCls = NSClassFromString(@"WKConversationVC");
        if (convCls) {
            UIViewController *vc = [[convCls alloc] init];
            @try {
                [vc setValue:channel forKey:@"channel"];
                [[WKNavigationManager shared] pushViewController:vc animated:YES];
            } @catch (__unused NSException *ex) {}
        }
    };

    if (self.presentingViewController) {
        [self dismissViewControllerAnimated:YES completion:openBlock];
    } else {
        if (self.navigationController) {
            [self.navigationController popViewControllerAnimated:NO];
        }
        openBlock();
    }
}

#pragma mark - WKNavigationDelegate & WKUIDelegate

- (void)webView:(WKWebView *)webView
decidePolicyForNavigationAction:(WKNavigationAction *)navigationAction
decisionHandler:(void (^)(WKNavigationActionPolicy))decisionHandler {
    NSURL *url = navigationAction.request.URL;
    NSString *scheme = url.scheme.lowercaseString ?: @"";
    if ([scheme isEqualToString:@"tel"] || [scheme isEqualToString:@"mailto"]) {
        if ([[UIApplication sharedApplication] canOpenURL:url]) {
            [[UIApplication sharedApplication] openURL:url options:@{} completionHandler:nil];
        }
        decisionHandler(WKNavigationActionPolicyCancel);
        return;
    }
    if ([url.path.lowercaseString hasSuffix:@"/instances/export.csv"]) {
        [[UIApplication sharedApplication] openURL:url options:@{} completionHandler:nil];
        decisionHandler(WKNavigationActionPolicyCancel);
        return;
    }
    decisionHandler(WKNavigationActionPolicyAllow);
}

- (nullable WKWebView *)webView:(WKWebView *)webView
 createWebViewWithConfiguration:(WKWebViewConfiguration *)configuration
            forNavigationAction:(WKNavigationAction *)navigationAction
                 windowFeatures:(WKWindowFeatures *)windowFeatures {
    if (!navigationAction.targetFrame.isMainFrame && navigationAction.request.URL) {
        NSURL *url = navigationAction.request.URL;
        if ([url.path.lowercaseString hasSuffix:@".csv"] || [url.path containsString:@"/files/"]) {
            [[UIApplication sharedApplication] openURL:url options:@{} completionHandler:nil];
        } else {
            [webView loadRequest:navigationAction.request];
        }
    }
    return nil;
}

- (void)webView:(WKWebView *)webView
didReceiveAuthenticationChallenge:(NSURLAuthenticationChallenge *)challenge
completionHandler:(void (^)(NSURLSessionAuthChallengeDisposition, NSURLCredential * _Nullable))completionHandler {
    NSURLCredential *cred = nil;
    if (enpuOaEvaluateChallenge(challenge, &cred)) {
        completionHandler(NSURLSessionAuthChallengeUseCredential, cred);
        return;
    }
    completionHandler(NSURLSessionAuthChallengePerformDefaultHandling, nil);
}

- (void)webView:(WKWebView *)webView
runJavaScriptAlertPanelWithMessage:(NSString *)message
initiatedByFrame:(WKFrameInfo *)frame
completionHandler:(void (^)(void))completionHandler {
    UIAlertController *alert = [UIAlertController alertControllerWithTitle:@"提示"
                                                                   message:message ?: @""
                                                            preferredStyle:UIAlertControllerStyleAlert];
    [alert addAction:[UIAlertAction actionWithTitle:@"确定" style:UIAlertActionStyleDefault handler:^(__unused UIAlertAction *action) {
        completionHandler();
    }]];
    [self presentViewController:alert animated:YES completion:nil];
}

- (void)webView:(WKWebView *)webView
runJavaScriptConfirmPanelWithMessage:(NSString *)message
initiatedByFrame:(WKFrameInfo *)frame
completionHandler:(void (^)(BOOL))completionHandler {
    UIAlertController *alert = [UIAlertController alertControllerWithTitle:@"请确认"
                                                                   message:message ?: @""
                                                            preferredStyle:UIAlertControllerStyleAlert];
    [alert addAction:[UIAlertAction actionWithTitle:@"取消" style:UIAlertActionStyleCancel handler:^(__unused UIAlertAction *action) {
        completionHandler(NO);
    }]];
    [alert addAction:[UIAlertAction actionWithTitle:@"确定" style:UIAlertActionStyleDefault handler:^(__unused UIAlertAction *action) {
        completionHandler(YES);
    }]];
    [self presentViewController:alert animated:YES completion:nil];
}

@end

#pragma mark - EnpuOaManager 单例实现

@interface EnpuOaManager () <WKAppDelegate, WKChatManagerDelegate>

@property (nonatomic, assign) BOOL started;
@property (nonatomic, assign, readwrite) NSInteger pendingBadgeCount;
@property (nonatomic, assign) NSInteger latestInstanceId;
@property (nonatomic, strong, nullable) NSTimer *pollTimer;
@property (nonatomic, weak, nullable) EnpuOaWebViewController *activeWebVC;
@property (nonatomic, strong, nullable) UIButton *floatingQuickButton;
@property (nonatomic, strong, nullable) UILabel *floatingBadgeLabel;

@end

@implementation EnpuOaManager

+ (instancetype)shared {
    static EnpuOaManager *instance = nil;
    static dispatch_once_t onceToken;
    dispatch_once(&onceToken, ^{
        instance = [[EnpuOaManager alloc] init];
    });
    return instance;
}

- (void)start {
    if (self.started) {
        return;
    }
    self.started = YES;

    [self registerNativeEntries];
    [[WKApp shared] addDelegate:self];
    [[WKSDK shared].chatManager addDelegate:self];

    [[NSNotificationCenter defaultCenter] addObserver:self
                                             selector:@selector(handleAppDidBecomeActive)
                                                 name:UIApplicationDidBecomeActiveNotification
                                               object:nil];

    [self refreshBadgeFromServer];
    self.pollTimer = [NSTimer scheduledTimerWithTimeInterval:6.0
                                                      target:self
                                                    selector:@selector(handlePeriodicSync)
                                                    userInfo:nil
                                                     repeats:YES];
}

- (void)handleAppDidBecomeActive {
    [self refreshBadgeFromServer];
    [self syncFloatingEntryAttachment];
}

- (void)handlePeriodicSync {
    [self syncFloatingEntryAttachment];
}

- (void)appLoginSuccess {
    dispatch_async(dispatch_get_main_queue(), ^{
        [self refreshBadgeFromServer];
        [self syncFloatingEntryAttachment];
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(2.5 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
            // 空闲预热共享 WKProcessPool，减少首次点击进入工作台的 WebContent 进程冷启动延迟
            (void)enpuOaSharedProcessPool();
        });
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(3.5 * NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
            [self checkAppUpdateManual:NO];
        });
    });
}

- (NSString *)apiOrigin {
    NSString *rawApi = [WKApp shared].config.apiBaseUrl ?: @"";
    rawApi = [rawApi stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
    while ([rawApi hasSuffix:@"/"]) {
        rawApi = [rawApi substringToIndex:rawApi.length - 1];
    }
    if (rawApi.length >= 3 && [[rawApi substringFromIndex:rawApi.length - 3].lowercaseString isEqualToString:@"/v1"]) {
        rawApi = [rawApi substringToIndex:rawApi.length - 3];
    }
    while ([rawApi hasSuffix:@"/"]) {
        rawApi = [rawApi substringToIndex:rawApi.length - 1];
    }
    return rawApi;
}

- (NSString *)installedVersionString {
    NSString *ver = [[NSBundle mainBundle] objectForInfoDictionaryKey:@"CFBundleShortVersionString"];
    return (ver.length > 0) ? ver : @"1.0.0";
}

- (void)checkAppUpdateManual:(BOOL)manual {
    NSString *origin = [self apiOrigin];
    if (origin.length == 0) {
        return;
    }
    NSString *curVer = [self installedVersionString];
    NSString *curBuild = [[NSBundle mainBundle] objectForInfoDictionaryKey:@"CFBundleVersion"] ?: @"1";
    NSString *urlStr = [NSString stringWithFormat:@"%@/v1/oa/releases/check?platform=ios&current_version=%@&version_code=%@",
                        origin, enpuOaQueryEncode(curVer), enpuOaQueryEncode(curBuild)];
    NSURL *url = [NSURL URLWithString:urlStr];
    if (!url) {
        return;
    }
    NSURLRequest *req = [NSURLRequest requestWithURL:url cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:10.0];
    [[[NSURLSession sharedSession] dataTaskWithRequest:req completionHandler:^(NSData * _Nullable data, NSURLResponse * _Nullable response, NSError * _Nullable error) {
        if (error || !data) {
            return;
        }
        id obj = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
        if (![obj isKindOfClass:[NSDictionary class]]) {
            return;
        }
        NSDictionary *dict = (NSDictionary *)obj;
        BOOL hasUpdate = [dict[@"has_update"] boolValue];
        NSString *latestVer = [dict[@"latest_version"] isKindOfClass:[NSString class]] ? dict[@"latest_version"] : curVer;
        NSString *title = [dict[@"title"] isKindOfClass:[NSString class]] ? dict[@"title"] : @"新版本已发布";
        BOOL isForce = [dict[@"is_force"] boolValue];
        NSString *portalUrl = [dict[@"download_url"] isKindOfClass:[NSString class]] ? dict[@"download_url"] : @"";
        NSArray *notes = [dict[@"notes"] isKindOfClass:[NSArray class]] ? dict[@"notes"] : @[];

        dispatch_async(dispatch_get_main_queue(), ^{
            UIViewController *topVC = enpuOaTopViewController();
            if (!topVC) {
                return;
            }
            if (!hasUpdate) {
                if (manual) {
                    UIAlertController *upToDate = [UIAlertController alertControllerWithTitle:@"已是最新版本"
                                                                                      message:[NSString stringWithFormat:@"当前版本：v%@", curVer]
                                                                               preferredStyle:UIAlertControllerStyleAlert];
                    [upToDate addAction:[UIAlertAction actionWithTitle:@"知道了" style:UIAlertActionStyleDefault handler:nil]];
                    [topVC presentViewController:upToDate animated:YES completion:nil];
                }
                return;
            }
            NSMutableString *msg = [NSMutableString stringWithFormat:@"当前版本：v%@ → 最新版本：v%@\n\n", curVer, latestVer];
            for (id item in notes) {
                if ([item isKindOfClass:[NSString class]] && [(NSString *)item length] > 0) {
                    [msg appendFormat:@"• %@\n", item];
                }
            }
            UIAlertController *alert = [UIAlertController alertControllerWithTitle:[NSString stringWithFormat:@"发现新版本 v%@ · %@", latestVer, title]
                                                                           message:[msg stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]]
                                                                    preferredStyle:UIAlertControllerStyleAlert];
            if (!isForce) {
                [alert addAction:[UIAlertAction actionWithTitle:@"稍后提醒" style:UIAlertActionStyleCancel handler:nil]];
            }
            [alert addAction:[UIAlertAction actionWithTitle:@"前往下载更新" style:UIAlertActionStyleDefault handler:^(__unused UIAlertAction * _Nonnull action) {
                NSURL *u = [NSURL URLWithString:portalUrl];
                if (u) {
                    [[UIApplication sharedApplication] openURL:u options:@{} completionHandler:nil];
                }
            }]];
            [topVC presentViewController:alert animated:YES completion:nil];
        });
    }] resume];
}

- (void)appLogout {
    dispatch_async(dispatch_get_main_queue(), ^{
        [self applyBadgeCount:@(0)];
        [self.floatingQuickButton removeFromSuperview];
    });
}

#pragma mark - WKChatManagerDelegate 实时监听审批系统号推送

- (void)onRecvMessages:(NSArray<WKMessage *> *)messages left:(NSInteger)left {
    if (messages.count == 0) {
        return;
    }
    BOOL hitApproval = NO;
    NSRegularExpression *regex = [NSRegularExpression regularExpressionWithPattern:@"#OA_INST:(\\d+)#" options:0 error:nil];
    for (WKMessage *msg in messages) {
        BOOL fromBot = [msg.fromUid isEqualToString:kEnpuOaApprovalBotUid] ||
                       [msg.channel.channelId isEqualToString:kEnpuOaApprovalBotUid];
        NSString *digest = [msg.content respondsToSelector:@selector(conversationDigest)] ? [msg.content conversationDigest] : @"";
        if (fromBot || [digest containsString:@"#OA_INST:"]) {
            hitApproval = YES;
            if (digest.length > 0 && regex) {
                NSTextCheckingResult *m = [regex firstMatchInString:digest options:0 range:NSMakeRange(0, digest.length)];
                if (m && m.numberOfRanges > 1) {
                    NSInteger instId = [[digest substringWithRange:[m rangeAtIndex:1]] integerValue];
                    if (instId > 0) {
                        self.latestInstanceId = instId;
                    }
                }
            }
        }
    }
    if (hitApproval && left == 0) {
        [self refreshBadgeFromServer];
    }
}

#pragma mark - 注册多处原生快捷入口（聊天工具面板 + 通讯录顶栏 + 我的页面 + 主界面悬浮胶囊）

- (void)registerNativeEntries {
    __weak typeof(self) weakSelf = self;

    // 1. 聊天输入框「+」更多面板（WKPOINT_CATEGORY_PANELMORE_ITEMS）
    [[WKApp shared] setMethod:@"panelmore.enpu.oa.approval" handler:^id _Nullable(id _Nonnull param) {
        id<WKConversationContext> ctx = [param isKindOfClass:[NSDictionary class]] ? param[@"context"] : nil;
        if (!ctx) {
            return nil;
        }
        BOOL isApprovalChat = [ctx.channel.channelId isEqualToString:kEnpuOaApprovalBotUid];
        UIImage *icon = enpuOaRenderBadgeIcon(@"checkmark.seal.fill", 48.0, 12.0, 22.0);
        NSString *title = (isApprovalChat && weakSelf.latestInstanceId > 0) ? @"查看审批单" : @"审批工作台";
        return [WKMoreItemModel initWithImage:icon title:title onClick:^(__unused id<WKConversationContext> _Nonnull conversationContext) {
            NSInteger targetInst = isApprovalChat ? weakSelf.latestInstanceId : 0;
            [weakSelf presentWorkspaceWithTab:@"approval" instanceId:targetInst];
        }];
    } category:WKPOINT_CATEGORY_PANELMORE_ITEMS sort:8880];

    [[WKApp shared] setMethod:@"panelmore.enpu.oa.org" handler:^id _Nullable(id _Nonnull param) {
        id<WKConversationContext> ctx = [param isKindOfClass:[NSDictionary class]] ? param[@"context"] : nil;
        if (!ctx) {
            return nil;
        }
        UIImage *icon = enpuOaRenderBadgeIcon(@"person.3.fill", 48.0, 12.0, 20.0);
        return [WKMoreItemModel initWithImage:icon title:@"组织架构" onClick:^(__unused id<WKConversationContext> _Nonnull conversationContext) {
            [weakSelf presentWorkspaceWithTab:@"org" instanceId:0];
        }];
    } category:WKPOINT_CATEGORY_PANELMORE_ITEMS sort:8870];

    // 2. 聊天底部快捷工具栏（WKPOINT_CATEGORY_PANELFUNCITEM）
    [[WKApp shared] setMethod:@"panelfunc.enpu.oa.approval" handler:^id _Nullable(id _Nonnull param) {
        id<WKConversationContext> ctx = [param isKindOfClass:[NSDictionary class]] ? param[@"context"] : nil;
        if (!ctx) {
            return nil;
        }
        return [[EnpuOaPanelFuncItem alloc] initWithTab:@"approval" sort:5300];
    } category:WKPOINT_CATEGORY_PANELFUNCITEM sort:5300];

    [[WKApp shared] setMethod:@"panelfunc.enpu.oa.org" handler:^id _Nullable(id _Nonnull param) {
        id<WKConversationContext> ctx = [param isKindOfClass:[NSDictionary class]] ? param[@"context"] : nil;
        if (!ctx) {
            return nil;
        }
        return [[EnpuOaPanelFuncItem alloc] initWithTab:@"org" sort:5400];
    } category:WKPOINT_CATEGORY_PANELFUNCITEM sort:5400];

    // 3. 「我的」个人中心列表（动态反射调用 WKMeItem initWithTitle:icon:onClick:，100% 编译零耦合）
    [[WKApp shared] setMethod:@"me.enpu.oa.approval" handler:^id _Nullable(__unused id _Nonnull param) {
        Class meCls = NSClassFromString(@"WKMeItem");
        SEL initSel = NSSelectorFromString(@"initWithTitle:icon:onClick:");
        if (!meCls || ![meCls respondsToSelector:initSel]) {
            return nil;
        }
        UIImage *icon = enpuOaRenderBadgeIcon(@"checkmark.seal.fill", 26.0, 6.0, 13.0);
        NSInteger badge = weakSelf.pendingBadgeCount;
        NSString *title = badge > 0 ? [NSString stringWithFormat:@"审批工作台 (%ld)", (long)badge] : @"审批工作台";
        void (^clickBlock)(void) = ^{
            [weakSelf presentWorkspaceWithTab:@"approval" instanceId:0];
        };
        return ((id (*)(id, SEL, NSString *, UIImage *, dispatch_block_t))objc_msgSend)(meCls, initSel, title, icon, clickBlock);
    } category:@"me" sort:9600];

    [[WKApp shared] setMethod:@"me.enpu.oa.org" handler:^id _Nullable(__unused id _Nonnull param) {
        Class meCls = NSClassFromString(@"WKMeItem");
        SEL initSel = NSSelectorFromString(@"initWithTitle:icon:onClick:");
        if (!meCls || ![meCls respondsToSelector:initSel]) {
            return nil;
        }
        UIImage *icon = enpuOaRenderBadgeIcon(@"person.3.fill", 26.0, 6.0, 12.0);
        void (^clickBlock)(void) = ^{
            [weakSelf presentWorkspaceWithTab:@"org" instanceId:0];
        };
        return ((id (*)(id, SEL, NSString *, UIImage *, dispatch_block_t))objc_msgSend)(meCls, initSel, @"企业组织架构", icon, clickBlock);
    } category:@"me" sort:9550];

    [[WKApp shared] setMethod:@"me.enpu.check.update" handler:^id _Nullable(__unused id _Nonnull param) {
        Class meCls = NSClassFromString(@"WKMeItem");
        SEL initSel = NSSelectorFromString(@"initWithTitle:icon:onClick:");
        if (!meCls || ![meCls respondsToSelector:initSel]) {
            return nil;
        }
        UIImage *icon = enpuOaRenderBadgeIcon(@"arrow.down.circle.fill", 26.0, 6.0, 12.5);
        NSString *title = [NSString stringWithFormat:@"版本与检查更新 (v%@)", [weakSelf installedVersionString]];
        void (^clickBlock)(void) = ^{
            [weakSelf checkAppUpdateManual:YES];
        };
        return ((id (*)(id, SEL, NSString *, UIImage *, dispatch_block_t))objc_msgSend)(meCls, initSel, title, icon, clickBlock);
    } category:@"me" sort:9500];

    // 4. 「通讯录」顶部固定栏（动态反射调用 WKContactsHeaderItem initWithSid:title:icon:moduleID:onClick:）
    [[WKApp shared] setMethod:@"contacts.header.enpu.org" handler:^id _Nullable(__unused id _Nonnull param) {
        Class hdrCls = NSClassFromString(@"WKContactsHeaderItem");
        SEL initSel = NSSelectorFromString(@"initWithSid:title:icon:moduleID:onClick:");
        if (!hdrCls || ![hdrCls respondsToSelector:initSel]) {
            return nil;
        }
        UIImage *icon = enpuOaRenderBadgeIcon(@"person.3.fill", 40.0, 10.0, 18.0);
        void (^clickBlock)(void) = ^{
            [weakSelf presentWorkspaceWithTab:@"org" instanceId:0];
        };
        return ((id (*)(id, SEL, NSString *, NSString *, id, NSString *, dispatch_block_t))objc_msgSend)(
            hdrCls, initSel, @"enpu_oa_org", @"企业组织架构", icon, @"EnpuOA", clickBlock
        );
    } category:@"contacts.header.item" sort:9500];

    [[WKApp shared] setMethod:@"contacts.header.enpu.approval" handler:^id _Nullable(__unused id _Nonnull param) {
        Class hdrCls = NSClassFromString(@"WKContactsHeaderItem");
        SEL initSel = NSSelectorFromString(@"initWithSid:title:icon:moduleID:onClick:");
        if (!hdrCls || ![hdrCls respondsToSelector:initSel]) {
            return nil;
        }
        UIImage *icon = enpuOaRenderBadgeIcon(@"checkmark.seal.fill", 40.0, 10.0, 19.0);
        void (^clickBlock)(void) = ^{
            [weakSelf presentWorkspaceWithTab:@"approval" instanceId:0];
        };
        id item = ((id (*)(id, SEL, NSString *, NSString *, id, NSString *, dispatch_block_t))objc_msgSend)(
            hdrCls, initSel, @"enpu_oa_approval", @"审批工作台", icon, @"EnpuOA", clickBlock
        );
        if (item && weakSelf.pendingBadgeCount > 0) {
            @try {
                [item setValue:[NSString stringWithFormat:@"%ld", (long)weakSelf.pendingBadgeCount] forKey:@"badgeValue"];
            } @catch (__unused NSException *ex) {}
        }
        return item;
    } category:@"contacts.header.item" sort:9450];
}

#pragma mark - 主界面 UITabBarController 悬浮工作台快捷胶囊（带实时待办红点，支持拖拽停靠）

- (nullable UITabBarController *)findActiveMainTabBarController {
    UIWindow *win = enpuOaKeyWindow();
    UIViewController *root = win.rootViewController;
    if ([root isKindOfClass:[UITabBarController class]]) {
        return (UITabBarController *)root;
    }
    if ([root isKindOfClass:[UINavigationController class]]) {
        UINavigationController *nav = (UINavigationController *)root;
        if (nav.viewControllers.count == 1 && [nav.viewControllers.firstObject isKindOfClass:[UITabBarController class]]) {
            return (UITabBarController *)nav.viewControllers.firstObject;
        }
    }
    return nil;
}

- (void)syncFloatingEntryAttachment {
    dispatch_async(dispatch_get_main_queue(), ^{
        NSString *uid = [WKApp shared].loginInfo.uid ?: @"";
        NSString *token = [WKApp shared].loginInfo.token ?: @"";
        UITabBarController *tabVC = [self findActiveMainTabBarController];
        if (uid.length == 0 || token.length == 0 || !tabVC || !tabVC.isViewLoaded) {
            self.floatingQuickButton.hidden = YES;
            return;
        }

        if (!self.floatingQuickButton) {
            UIButton *btn = [UIButton buttonWithType:UIButtonTypeSystem];
            btn.backgroundColor = enpuOaColorHex(0x4A90E2, 0.96);
            [btn setTitle:@" 审批/组织" forState:UIControlStateNormal];
            [btn setTitleColor:[UIColor whiteColor] forState:UIControlStateNormal];
            btn.titleLabel.font = [UIFont systemFontOfSize:13.0 weight:UIFontWeightSemibold];
            UIImageSymbolConfiguration *symCfg = [UIImageSymbolConfiguration configurationWithPointSize:13.5 weight:UIImageSymbolWeightSemibold];
            [btn setImage:[UIImage systemImageNamed:@"checkmark.seal.fill" withConfiguration:symCfg] forState:UIControlStateNormal];
            btn.tintColor = [UIColor whiteColor];
            btn.layer.cornerRadius = 20.0;
            btn.layer.shadowColor = enpuOaColorHex(0x1E3A5F, 1.0).CGColor;
            btn.layer.shadowOpacity = 0.26;
            btn.layer.shadowRadius = 8.0;
            btn.layer.shadowOffset = CGSizeMake(0.0, 4.0);
            [btn addTarget:self action:@selector(handleFloatingQuickTap) forControlEvents:UIControlEventTouchUpInside];

            UIPanGestureRecognizer *pan = [[UIPanGestureRecognizer alloc] initWithTarget:self action:@selector(handleFloatingPan:)];
            [btn addGestureRecognizer:pan];

            UILabel *badgeLbl = [[UILabel alloc] initWithFrame:CGRectMake(84.0, -5.0, 20.0, 20.0)];
            badgeLbl.backgroundColor = enpuOaColorHex(0xEF4444, 1.0);
            badgeLbl.textColor = [UIColor whiteColor];
            badgeLbl.font = [UIFont systemFontOfSize:11.0 weight:UIFontWeightBold];
            badgeLbl.textAlignment = NSTextAlignmentCenter;
            badgeLbl.layer.cornerRadius = 10.0;
            badgeLbl.layer.masksToBounds = YES;
            badgeLbl.hidden = YES;
            [btn addSubview:badgeLbl];

            self.floatingQuickButton = btn;
            self.floatingBadgeLabel = badgeLbl;
        }

        if (self.floatingQuickButton.superview != tabVC.view) {
            CGRect bounds = tabVC.view.bounds;
            CGFloat tabH = tabVC.tabBar.frame.size.height > 0 ? tabVC.tabBar.frame.size.height : 83.0;
            CGFloat btnW = 102.0;
            CGFloat btnH = 40.0;
            self.floatingQuickButton.frame = CGRectMake(bounds.size.width - btnW - 14.0,
                                                        bounds.size.height - tabH - btnH - 18.0,
                                                        btnW,
                                                        btnH);
            [tabVC.view addSubview:self.floatingQuickButton];
        }
        self.floatingQuickButton.hidden = NO;
        [self updateFloatingBadgeUI];
    });
}

- (void)handleFloatingPan:(UIPanGestureRecognizer *)pan {
    UIView *btn = pan.view;
    UIView *host = btn.superview;
    if (!btn || !host) {
        return;
    }
    CGPoint delta = [pan translationInView:host];
    CGPoint next = CGPointMake(btn.center.x + delta.x, btn.center.y + delta.y);
    UIEdgeInsets safe = host.safeAreaInsets;
    CGFloat halfW = btn.bounds.size.width * 0.5;
    CGFloat halfH = btn.bounds.size.height * 0.5;
    next.x = MIN(MAX(next.x, halfW + 8.0), host.bounds.size.width - halfW - 8.0);
    next.y = MIN(MAX(next.y, safe.top + halfH + 48.0), host.bounds.size.height - safe.bottom - halfH - 56.0);
    btn.center = next;
    [pan setTranslation:CGPointZero inView:host];
}

- (void)handleFloatingQuickTap {
    [self presentWorkspaceWithTab:@"approval" instanceId:0];
}

#pragma mark - 打开免登工作台与服务端角标同步

- (void)presentWorkspaceWithTab:(NSString *)tab instanceId:(NSInteger)instanceId {
    dispatch_async(dispatch_get_main_queue(), ^{
        NSString *uid = [WKApp shared].loginInfo.uid ?: @"";
        NSString *token = [WKApp shared].loginInfo.token ?: @"";
        if (uid.length == 0 || token.length == 0) {
            return;
        }
        if (self.activeWebVC && self.activeWebVC.presentingViewController) {
            [self.activeWebVC switchToTab:tab instanceId:instanceId];
            return;
        }
        EnpuOaWebViewController *vc = [[EnpuOaWebViewController alloc] initWithTab:tab instanceId:instanceId];
        vc.modalPresentationStyle = UIModalPresentationFullScreen;
        self.activeWebVC = vc;
        UIViewController *topVC = enpuOaTopViewController();
        if (topVC && topVC != vc) {
            [topVC presentViewController:vc animated:YES completion:nil];
        }
    });
}

- (void)applyBadgeCount:(NSNumber *)countObj {
    dispatch_async(dispatch_get_main_queue(), ^{
        NSInteger safe = MAX(0, [countObj integerValue]);
        self.pendingBadgeCount = safe;
        [self updateFloatingBadgeUI];
        [[NSNotificationCenter defaultCenter] postNotificationName:@"notify.contacts.header.update" object:nil];
    });
}

- (void)updateFloatingBadgeUI {
    if (!self.floatingBadgeLabel) {
        return;
    }
    if (self.pendingBadgeCount <= 0) {
        self.floatingBadgeLabel.hidden = YES;
    } else {
        NSString *txt = self.pendingBadgeCount > 99 ? @"99+" : [NSString stringWithFormat:@"%ld", (long)self.pendingBadgeCount];
        self.floatingBadgeLabel.text = txt;
        CGFloat w = MAX(20.0, txt.length * 7.5 + 8.0);
        self.floatingBadgeLabel.frame = CGRectMake(self.floatingQuickButton.bounds.size.width - w + 4.0, -6.0, w, 20.0);
        self.floatingBadgeLabel.hidden = NO;
    }
}

- (void)refreshBadgeFromServer {
    NSString *rawApi = [WKApp shared].config.apiBaseUrl ?: @"";
    rawApi = [rawApi stringByTrimmingCharactersInSet:[NSCharacterSet whitespaceAndNewlineCharacterSet]];
    while ([rawApi hasSuffix:@"/"]) {
        rawApi = [rawApi substringToIndex:rawApi.length - 1];
    }
    if (rawApi.length >= 3 && [[rawApi substringFromIndex:rawApi.length - 3].lowercaseString isEqualToString:@"/v1"]) {
        rawApi = [rawApi substringToIndex:rawApi.length - 3];
    }
    while ([rawApi hasSuffix:@"/"]) {
        rawApi = [rawApi substringToIndex:rawApi.length - 1];
    }

    NSString *uid = [WKApp shared].loginInfo.uid ?: @"";
    NSString *token = [WKApp shared].loginInfo.token ?: @"";
    if (rawApi.length == 0 || uid.length == 0 || token.length == 0) {
        [self applyBadgeCount:@(0)];
        return;
    }

    [self fetchBadgeWithOrigin:rawApi uid:uid token:token path:@"/v1/oa/auth/badges" allowFallback:YES];
}

- (void)fetchBadgeWithOrigin:(NSString *)rawApi
                         uid:(NSString *)uid
                       token:(NSString *)token
                        path:(NSString *)path
               allowFallback:(BOOL)allowFallback {
    NSString *urlStr = [NSString stringWithFormat:@"%@%@?uid=%@", rawApi, path, enpuOaQueryEncode(uid)];
    NSURL *url = [NSURL URLWithString:urlStr];
    if (!url) {
        return;
    }

    NSMutableURLRequest *req = [NSMutableURLRequest requestWithURL:url];
    req.HTTPMethod = @"GET";
    req.timeoutInterval = 8.0;
    [req setValue:token forHTTPHeaderField:@"token"];
    [req setValue:[NSString stringWithFormat:@"Bearer %@", token] forHTTPHeaderField:@"Authorization"];
    [req setValue:uid forHTTPHeaderField:@"X-OA-UID"];

    __weak typeof(self) weakSelf = self;
    NSURLSessionDataTask *task = [[NSURLSession sharedSession] dataTaskWithRequest:req
                                                                 completionHandler:^(NSData * _Nullable data, NSURLResponse * _Nullable response, NSError * _Nullable error) {
        if (error) {
            return;
        }
        if ([response isKindOfClass:[NSHTTPURLResponse class]]) {
            NSInteger code = ((NSHTTPURLResponse *)response).statusCode;
            if (code == 404 && allowFallback) {
                [weakSelf fetchBadgeWithOrigin:rawApi uid:uid token:token path:@"/v1/oa/auth/me" allowFallback:NO];
                return;
            }
            if (code != 200) {
                return;
            }
        }
        if (!data) {
            return;
        }
        id obj = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
        if (![obj isKindOfClass:[NSDictionary class]]) {
            return;
        }
        NSDictionary *badges = [obj[@"badges"] isKindOfClass:[NSDictionary class]] ? obj[@"badges"] : nil;
        NSInteger count = 0;
        if ([badges[@"total_attention"] respondsToSelector:@selector(integerValue)]) {
            count = [badges[@"total_attention"] integerValue];
        } else if ([badges[@"pending_todo"] respondsToSelector:@selector(integerValue)]) {
            count = [badges[@"pending_todo"] integerValue];
        }
        [weakSelf applyBadgeCount:@(count)];
    }];
    [task resume];
}

@end

NS_ASSUME_NONNULL_END
