// Separate technology adapter simulating a partner bank's legacy interface.
const express = require('express');
const app = express();
app.use(express.json({limit:'32kb'}));
app.get('/health', (_req,res)=>res.json({status:'ok',system:'PartnerBank-Legacy',runtime:'Node.js'}));
app.get('/quote', (req,res)=>{
  const amount = Number(req.query.amount || 100);
  const from = String(req.query.from || 'EUR').toUpperCase();
  const to = String(req.query.to || 'USD').toUpperCase();
  if (!Number.isFinite(amount) || amount <= 0 || from !== 'EUR' || to !== 'USD') return res.status(400).json({error:'Invalid quote request'});
  const rate = 1.08;
  res.json({messageType:'LEGACY_FX_QUOTE',provider:'PartnerBank',from,to,amount:Number(amount.toFixed(2)),rate,converted:Number((amount*rate).toFixed(2)),currency:to,protocol:'HTTP/JSON',generatedAt:new Date().toISOString()});
});
const port=process.env.PORT||3001;
app.listen(port,'0.0.0.0',()=>console.log(`Legacy adapter listening on ${port}`));
