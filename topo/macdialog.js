// Topo's windows on macOS, drawn by AppKit through osascript's JavaScript bridge (see macdialog.py).
// KiCad's Tk (8.6.12) loses mouse clicks on recent macOS, so Topo doesn't use it there.
// argv[0]: JSON request. Prints a JSON answer.
ObjC.import('Cocoa');
// AppKit constants by value: the bridge doesn't know the newer names.
// alert style 1 informational, 2 critical; activation policy 1 accessory (no Dock icon);
// window level 3 floating; bezel border 2;
// style mask 128 borderless non-activating panel; backing 2 buffered; box type 4 custom.

var chosen = null;                      // the index of the button clicked
ObjC.registerSubclass({name: 'TopoTarget', methods: {'clicked:': {
    types: ['void', ['id']], implementation: function (sender) { chosen = Number(sender.tag); }}}});

function place(win, a, bottom) {
    // a.window, a.display: [left, top, width, height], y down from the main display's top.
    var size = win.frame.size, w = size.width, h = size.height;
    if (!a.window) {                    // the editor wasn't found: the main display
        var f = $.NSScreen.screens.objectAtIndex(0).frame;
        a.window = a.display = [0, 0, f.size.width, f.size.height];
    }
    var r = a.window, d = a.display;
    var x = r[0] + (r[2] - w) / 2;
    var y = bottom ? r[1] + r[3] - h - 80 : r[1] + (r[3] - h) / 3;
    x = Math.min(Math.max(x, d[0]), d[0] + d[2] - w);
    y = Math.min(Math.max(y, d[1]), d[1] + d[3] - h);
    var mainHeight = $.NSScreen.screens.objectAtIndex(0).frame.size.height;   // AppKit counts y up
    win.setFrameOrigin($.NSMakePoint(x, mainHeight - y - h));
}

function textView(text, width, height) {
    var scroll = $.NSScrollView.alloc.initWithFrame($.NSMakeRect(0, 0, width, height));
    scroll.hasVerticalScroller = true;
    scroll.borderType = 2;
    var view = $.NSTextView.alloc.initWithFrame($.NSMakeRect(0, 0, width, height));
    view.editable = false;              // read-only, still selectable for copying
    view.string = text;
    view.font = $.NSFont.userFixedPitchFontOfSize(11);
    view.textContainerInset = $.NSMakeSize(4, 4);
    view.verticallyResizable = true;
    view.textContainer.widthTracksTextView = true;
    scroll.documentView = view;
    return scroll;
}

function alert(app, a) {
    var box = $.NSAlert.alloc.init;
    box.messageText = a.heading;
    box.alertStyle = a.error ? 2 : 1;
    var lines = a.text.split('\n');
    var long = a.text.length > 400 || lines.length > 8;
    var combo = null;
    if (a.kind === 'group') {
        box.informativeText = a.text;
        combo = $.NSComboBox.alloc.initWithFrame($.NSMakeRect(0, 0, 320, 26));
        combo.addItemsWithObjectValues($(a.choices));
        combo.stringValue = a.current;
        combo.completes = true;
        combo.numberOfVisibleItems = Math.min(15, Math.max(5, a.choices.length));
        var hint = $.NSTextField.labelWithString(a.hint);
        hint.textColor = $.NSColor.secondaryLabelColor;
        hint.font = $.NSFont.systemFontOfSize(11);
        hint.frame = $.NSMakeRect(0, 0, 320, 30);
        hint.cell.wraps = true;
        var stack = $.NSView.alloc.initWithFrame($.NSMakeRect(0, 0, 320, 62));
        combo.setFrameOrigin($.NSMakePoint(0, 34));
        stack.addSubview(combo);
        stack.addSubview(hint);
        box.accessoryView = stack;
    } else if (long) {
        var width = Math.min(760, Math.max(460, 7 * Math.max.apply(null, lines.map(function (l) { return l.length; }))));
        box.accessoryView = textView(a.text, width, Math.min(420, Math.max(120, 15 * lines.length + 12)));
    } else {
        box.informativeText = a.text;
    }
    // buttons come default first (Return); a "No" or "Cancel" answers Escape
    var target = $.TopoTarget.alloc.init;
    a.buttons.forEach(function (label, i) {
        var button = box.addButtonWithTitle(label);
        button.tag = i;
        button.target = target;
        button.action = 'clicked:';
        if (i > 0 && (label === 'No' || label === 'Cancel')) button.keyEquivalent = '\u001b';
    });
    box.layout;
    var win = box.window;
    if (combo) win.initialFirstResponder = combo;
    win.level = 3;                      // launched from KiCad, so it would open behind it
    place(win, a, false);
    app.activateIgnoringOtherApps(true);
    win.makeKeyAndOrderFront(null);
    // the window runs here rather than in runModal, which would centre it on the main display
    while (chosen === null) {
        var event = app.nextEventMatchingMaskUntilDateInModeDequeue(
            0xFFFFFFFF, $.NSDate.dateWithTimeIntervalSinceNow(0.25), 'kCFRunLoopDefaultMode', true);
        if (event) app.sendEvent(event);
    }
    win.orderOut(null);
    return {button: chosen, text: combo ? combo.stringValue.js : null};
}

function toast(app, a) {
    var label = $.NSTextField.wrappingLabelWithString(a.text);
    label.textColor = $.NSColor.whiteColor;
    label.font = $.NSFont.systemFontOfSize(14);
    label.preferredMaxLayoutWidth = 700;
    var size = label.fittingSize, width = Math.max(size.width, a.details ? 120 : 0);
    var height = size.height + (a.details ? 20 : 0);
    var panel = $.NSPanel.alloc.initWithContentRectStyleMaskBackingDefer(
        $.NSMakeRect(0, 0, width + 36, height + 24), 128,
        2, false);
    panel.opaque = false;
    panel.backgroundColor = $.NSColor.clearColor;
    panel.hasShadow = true;
    panel.level = 3;
    var back = $.NSBox.alloc.initWithFrame($.NSMakeRect(0, 0, width + 36, height + 24));
    back.boxType = 4;
    back.fillColor = $.NSColor.colorWithSRGBRedGreenBlueAlpha(0.176, 0.176, 0.176, 1);
    back.borderColor = $.NSColor.colorWithSRGBRedGreenBlueAlpha(0.333, 0.333, 0.333, 1);
    back.cornerRadius = 8;
    panel.contentView = back;
    label.frame = $.NSMakeRect(18, 12 + (a.details ? 20 : 0), width, size.height);
    back.addSubview(label);
    if (a.details) {
        var more = $.NSTextField.labelWithString('Click for details');
        more.textColor = $.NSColor.colorWithSRGBRedGreenBlueAlpha(0.541, 0.706, 0.973, 1);
        more.font = $.NSFont.systemFontOfSize(11);
        more.frame = $.NSMakeRect(18, 10, width, 16);
        back.addSubview(more);
    }
    place(panel, a, true);
    panel.orderFrontRegardless;
    // watch the mouse button while it shows (the panel never takes focus), then fade out
    var start = Date.now(), clicked = false, alpha = 1, wasDown = false;
    while (alpha > 0.05) {
        var event = app.nextEventMatchingMaskUntilDateInModeDequeue(     // waits 40 ms
            0xFFFFFFFF, $.NSDate.dateWithTimeIntervalSinceNow(0.04), 'kCFRunLoopDefaultMode', true);
        if (event) app.sendEvent(event);
        var down = ($.NSEvent.pressedMouseButtons & 1) !== 0;
        if (down && !wasDown && $.NSPointInRect($.NSEvent.mouseLocation, panel.frame)) { clicked = true; break; }
        wasDown = down;
        if (Date.now() - start > a.seconds * 1000) {
            alpha -= 0.08;
            panel.alphaValue = alpha;
        }
    }
    panel.orderOut(null);
    return {clicked: clicked};
}

function run(argv) {
    var a = JSON.parse(argv[0]);
    var app = $.NSApplication.sharedApplication;
    app.setActivationPolicy(1);   // no Dock icon
    return JSON.stringify(a.kind === 'toast' ? toast(app, a) : alert(app, a));
}
