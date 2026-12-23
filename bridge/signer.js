Java.perform(function () {
  var ctxApp = Java.use('android.app.ActivityThread').currentApplication();
  var Mtop = Java.use('mtopsdk.mtop.intf.Mtop');
  var m = Mtop.instance(ctxApp);
  var MtopRequest = Java.use('mtopsdk.mtop.domain.MtopRequest');
  var PB = Java.use('mtopsdk.mtop.protocol.builder.impl.InnerProtocolParamBuilderImpl');
  var Conv = Java.use('mtopsdk.mtop.protocol.converter.impl.InnerNetworkConverter');
  var conv = Conv.$new();
  var StringCls = Java.use('java.lang.String');

  function mapToJson(jm) {
    var out = {};
    var it = jm.keySet().iterator();
    while (it.hasNext()) {
      var k = it.next();
      var v = jm.get(k);
      out[String(k)] = (v === null) ? null : String(v);
    }
    return out;
  }

  rpc.exports = {
    ping: function () { return 'pong'; },
    sign: function (api, version, dataJson) {
      try {
        var req = MtopRequest.$new();
        req.setApiName(api);
        req.setVersion(version);
        req.setData(dataJson);
        var b = m.build.overload('mtopsdk.mtop.domain.MtopRequest', 'java.lang.String').call(m, req, m.getTtid());
        var c = b.createMtopContext(null);
        var pb = PB.$new();
        var params = pb.buildParams(c);
        var paramsJson = mapToJson(params);
        var headers = null;
        try {
          headers = conv.buildRequestHeaders.overload('java.util.Map', 'java.util.Map', 'boolean').call(conv, params, null, false);
        } catch (e1) {
          headers = null;
        }
        var out = { params: paramsJson, headers: headers ? mapToJson(headers) : null, reqId: String(b.requestId.value) };
        return JSON.stringify(out);
      } catch (e) {
        return JSON.stringify({ error: String(e), stack: String(e.stack).substring(0, 1000) });
      }
    }
  };
});
